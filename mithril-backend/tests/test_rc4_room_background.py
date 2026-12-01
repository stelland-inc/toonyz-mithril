"""K-4b (CD-36): the approved room a scene background maps to, ``app.core.rc4_room_background`` (pure) and
``app.services.rc4_room_background`` (the store read), on the in-process Firestore of the Bible tests. No emulator, no
network, $0.

What is proved, one acceptance criterion of the K-4b packet (00-scope, AC-1..AC-14) at a time: the background's
location ref is matched exactly against the approved version's ``placeIds`` only; one room or none (ambiguous, broken,
too many, unreadable, off, series and other roots all read as not approved); a production read counts only verified
approvals and never hides a candidate; every v1 record reads as ``room_labels`` and is not approved for a background
(the Bible-faced convention fails closed); and the lookup only reads.
"""

from __future__ import annotations

import copy
import logging

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc4_room_background as lookup
from app.services import rc3_bible_room_store as store
from app.services import rc4_room_background as service
from tests.rc3_bible_fake_firestore import FakeFirestore

ROOT = "projects/p1"
AT = "2026-12-01T10:00:00+07:00"
LATER = "2026-12-01T11:00:00+07:00"
OWNER = "owner:uid_owner"
APPROVERS = frozenset({"uid_owner"})
REF = "L_KITCHEN"
BG = f"BG:{REF}"

OPS = [{"op": "set", "field": "name", "value": {"en": "kitchen"}},
       {"op": "add_object", "objectId": "obj_fridge", "kindKey": "fridge", "category": "fixture",
        "name": {"en": "fridge"}},
       {"op": "set", "object": "obj_fridge", "field": "wall", "value": "N"},
       {"op": "set", "object": "obj_fridge", "field": "order", "value": 1}]


def history(key="room_kitchen", place_ids=(REF,), *, approve=True, verified=False):
    """A record made and (by default) approved by the owner, as ``rc3_bible_room_records`` makes it."""
    made = rooms.create(key, OPS, by=OWNER, at=AT, reason="the kitchen", place_ids=place_ids)["history"]
    if not approve:
        return made
    return rooms.approve(made, version=1, decisions=1, by=OWNER, at=LATER, reason="checked", approvers=APPROVERS,
                         identity_verified=verified)["history"]


@pytest.fixture
def bible_faced(monkeypatch):
    """K4B-Q1 is open, so no stored record states the Bible-faced convention: these tests give the convention reader
    that answer to reach the rest of the lookup. Every test without this fixture runs the real reader."""
    monkeypatch.setattr(lookup, "wall_convention", lambda read: lookup.BIBLE_FACED)


def pick(histories, background=BG, *, root=ROOT, production=False):
    return lookup.room_for_background(histories, background, root=root, production=production)


# --- AC-3: input shapes -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("given", "ref"), [
    ("BG:L_KITCHEN", "L_KITCHEN"), ("L_KITCHEN", "L_KITCHEN"), ("BG:a:b", "a:b"), ("BG:" + "x" * 128, "x" * 128),
    ("x" * 128, "x" * 128), ("BG:a-b_c", "a-b_c"),
])
def test_a_background_is_its_asset_id_or_its_bare_location_ref(given, ref):
    assert lookup.background_ref(given) == ref


@pytest.mark.parametrize("given", [
    None, 7, {"assetId": BG}, ["BG:L_KITCHEN"], b"BG:L_KITCHEN", "", "BG:", "CHAR:L_KITCHEN", "ITEM:L_KITCHEN",
    "bg:L_KITCHEN", "BG:L KITCHEN", "BG:" + "x" * 129, "x" * 129, "BG:L_KITCHEN\n", " L_KITCHEN",
])
def test_anything_else_is_not_a_background(given):
    assert lookup.background_ref(given) is None
    found = pick({"room_kitchen": history()}, given)
    assert (found["state"], found["why"], found["background"], found["room"]) == (
        "not_approved", lookup.NOT_A_BACKGROUND, None, None)


def test_the_diagnosis_codes_are_published_and_distinct():
    """C-05 and the packet read these words; a renamed code is a contract change (K-4)."""
    codes = ("ROOM_RECORDS_OFF", "NOT_A_BACKGROUND", "SERIES_GATE_CLOSED", "ROOT", "READ_FAILED", "TOO_MANY",
             "BROKEN_RECORD", "NO_ROOM", "AMBIGUOUS", "BEFORE_VERIFIED", "WALL_CONVENTION")
    assert [getattr(lookup, code) for code in codes] == list(codes)
    assert (lookup.RESULT_SCHEMA, lookup.APPROVED, lookup.NOT_APPROVED) == (
        "rc4.room_for_background.v1", "approved", "not_approved")


def test_a_result_with_no_candidates_has_an_empty_list():
    found = lookup.result("L_KITCHEN", lookup.NO_ROOM)
    assert found == {"schema": "rc4.room_for_background.v1", "background": "L_KITCHEN", "state": "not_approved",
                     "why": "NO_ROOM", "room": None, "candidates": []}
    assert type(found["candidates"]) is list
    assert lookup.result("L_KITCHEN", None, room={}, candidates=("a", "b"))["candidates"] == ["a", "b"]


# --- AC-6: the wall convention ----------------------------------------------------------------------------------------


def test_a_v1_record_states_no_convention_so_it_reads_as_room_labels():
    read = rooms.approved_room(history(), root=ROOT)
    assert read["state"] == "approved"
    assert lookup.wall_convention(read) == lookup.ROOM_LABELS == "room_labels"
    assert lookup.BIBLE_FACED == "bible_faced"
    assert lookup.wall_convention({}) == lookup.UNKNOWN_CONVENTION == "unknown"
    assert lookup.wall_convention({**read, "schema": "rc4.room_record.read.v2"}) == lookup.UNKNOWN_CONVENTION
    assert lookup.wall_convention({**read, "kind": "rc4.room"}) == lookup.UNKNOWN_CONVENTION


def test_a_room_without_the_bible_faced_convention_is_not_approved_for_a_background():
    found = pick({"room_kitchen": history()})
    assert (found["state"], found["why"], found["room"], found["candidates"]) == (
        "not_approved", lookup.WALL_CONVENTION, None, ["room_kitchen"])


def test_any_convention_but_bible_faced_is_not_approved(monkeypatch):
    for convention in (lookup.ROOM_LABELS, lookup.UNKNOWN_CONVENTION, "Bible_faced", "", None):
        monkeypatch.setattr(lookup, "wall_convention", lambda read, c=convention: c)
        assert pick({"room_kitchen": history()})["why"] == lookup.WALL_CONVENTION


# --- AC-2, AC-5: the approved room ------------------------------------------------------------------------------------


def test_the_one_approved_bible_faced_room_is_its_k4_read_with_the_convention_and_the_background(bible_faced):
    stored = history(place_ids=("L_HALL", REF))
    found = pick({"room_kitchen": stored})
    expected = {**rooms.approved_room(stored, root=ROOT), "wallConvention": lookup.BIBLE_FACED, "background": REF}
    assert found == {"schema": "rc4.room_for_background.v1", "background": REF, "state": "approved", "why": None,
                     "room": expected, "candidates": ["room_kitchen"]}
    assert found["room"]["walls"]["N"]["objects"][0]["objectId"] == "obj_fridge"
    assert pick({"room_kitchen": stored}, REF) == found  # the bare ref is the same background


# --- AC-4: which key matches ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("background", ["BG:L_kitchen", "BG:L_KITCHEN_2", "BG:L_KITCHE", "BG:room_kitchen",
                                        "BG:bg1", "BG:kitchen"])
def test_only_the_exact_location_ref_matches(bible_faced, background):
    found = pick({"room_kitchen": history()}, background)
    assert (found["state"], found["why"]) == ("not_approved", lookup.NO_ROOM)


def test_a_pending_versions_place_ids_never_match(bible_faced):
    approved = history(place_ids=("L_A",))
    reopened = rooms.change(approved, [{"op": "set_room", "field": "placeIds", "value": ["L_A", "L_B"]}], decisions=2,
                            by=OWNER, at=LATER, reason="also the hall")["history"]
    assert reopened["head"]["pending"] == 2
    assert pick({"room_kitchen": reopened}, "BG:L_B")["why"] == lookup.NO_ROOM
    assert pick({"room_kitchen": reopened}, "BG:L_A")["state"] == "approved"


# --- AC-7: not approved -----------------------------------------------------------------------------------------------


def test_no_record_or_only_an_unapproved_one_is_no_room(bible_faced):
    assert pick({})["why"] == lookup.NO_ROOM
    assert pick({"room_kitchen": history(approve=False)})["why"] == lookup.NO_ROOM
    assert pick({"room_hall": history("room_hall", ("L_HALL",))})["why"] == lookup.NO_ROOM


# --- AC-8: production -------------------------------------------------------------------------------------------------


def test_production_counts_only_a_verified_approval(bible_faced):
    before = {"room_kitchen": history(verified=False)}
    assert pick(before, production=True)["why"] == lookup.BEFORE_VERIFIED
    assert pick(before, production=True)["candidates"] == ["room_kitchen"]
    assert pick(before, production=False)["state"] == "approved"
    found = pick({"room_kitchen": history(verified=True)}, production=True)
    assert found["state"] == "approved" and found["room"]["approval"]["identity"] == rooms.VERIFIED


def test_a_room_approved_before_verification_is_never_hidden_behind_another(bible_faced):
    both = {"room_kitchen": history(verified=False), "room_kitchen_new": history("room_kitchen_new", verified=True)}
    found = pick(both, production=True)
    assert (found["why"], found["candidates"]) == (lookup.AMBIGUOUS, ["room_kitchen", "room_kitchen_new"])


def test_production_is_checked_before_the_convention():
    assert pick({"room_kitchen": history(verified=False)}, production=True)["why"] == lookup.BEFORE_VERIFIED


# --- AC-9: several candidates -----------------------------------------------------------------------------------------


def test_two_rooms_naming_one_place_are_ambiguous(bible_faced):
    both = {"room_b": history("room_b"), "room_a": history("room_a", ("L_HALL", REF)),
            "room_c": history("room_c", ("L_HALL",))}
    found = pick(both)
    assert (found["state"], found["why"], found["room"], found["candidates"]) == (
        "not_approved", lookup.AMBIGUOUS, None, ["room_a", "room_b"])
    assert pick(both, "BG:L_HALL")["candidates"] == ["room_a", "room_c"]


def test_ambiguity_is_found_without_the_convention_too():
    assert pick({"room_a": history("room_a"), "room_b": history("room_b")})["why"] == lookup.AMBIGUOUS


# --- AC-10: missing or invalid data -----------------------------------------------------------------------------------


def test_a_broken_record_makes_every_background_of_the_project_unanswerable(bible_faced):
    tampered = history("room_hall", ("L_HALL",))
    tampered["versions"][0]["content"]["placeIds"] = ["L_HALL", REF]
    good = history()
    for histories in ({"room_hall": tampered, "room_kitchen": good}, {"room_kitchen": good, "room_hall": tampered}):
        found = pick(histories)
        assert (found["state"], found["why"], found["candidates"]) == ("not_approved", lookup.BROKEN_RECORD,
                                                                       ["room_hall"])
    assert pick({"room_x": "not a history"})["why"] == lookup.BROKEN_RECORD
    assert pick({"room_x": {"head": {}}})["why"] == lookup.BROKEN_RECORD


def test_a_record_stored_under_another_key_is_broken(bible_faced):
    found = pick({"room_other": history("room_kitchen")})
    assert (found["why"], found["candidates"]) == (lookup.BROKEN_RECORD, ["room_other"])
    unapproved = pick({"room_other": history("room_kitchen", approve=False)})
    assert unapproved["why"] == lookup.BROKEN_RECORD


def test_a_record_with_no_history_is_no_room(bible_faced):
    assert pick({"room_kitchen": None})["why"] == lookup.NO_ROOM


# --- AC-11: root ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("root", "why"), [("series/s1", lookup.SERIES_GATE_CLOSED), ("users/u1", lookup.ROOT),
                                          ("", lookup.ROOT), (None, lookup.ROOT), ("project/p1", lookup.ROOT)])
def test_only_a_project_root_is_read(bible_faced, root, why):
    found = pick({"room_kitchen": history()}, root=root)
    assert (found["state"], found["why"], found["background"]) == ("not_approved", why, REF)


# --- AC-14: inputs unchanged ------------------------------------------------------------------------------------------


def test_the_histories_are_left_unchanged_and_the_room_is_a_copy(bible_faced):
    histories = {"room_kitchen": history(), "room_hall": history("room_hall", ("L_HALL",))}
    before = copy.deepcopy(histories)
    found = pick(histories)
    found["room"]["walls"]["N"]["objects"].clear()
    found["room"]["placeIds"].append("L_ELSEWHERE")
    assert histories == before
    assert pick(histories)["room"]["walls"]["N"]["objects"]


# --- the store read (app.services.rc4_room_background) ---------------------------------------------------------------


class ReadOnlyFirestore:
    """The fake Firestore with only its read calls: ``document(path).get()`` and ``collection(path).stream()``. Any
    other attribute (a transaction, a batch, a write) fails the test."""

    def __init__(self, db: FakeFirestore):
        self._db = db

    def document(self, path):
        return _Only(self._db.document(path), {"get", "id", "path"})

    def collection(self, path):
        return _Only(self._db.collection(path), {"stream", "where"})

    def __getattr__(self, name):
        raise AssertionError(f"the lookup used db.{name}")


class _Only:
    def __init__(self, inner, allowed):
        self._inner, self._allowed = inner, allowed

    def __getattr__(self, name):
        if name not in self._allowed:
            raise AssertionError(f"the lookup used .{name}")
        return getattr(self._inner, name)


async def stored(db, key="room_kitchen", place_ids=(REF,), *, approve=True, verified=False, root=ROOT):
    s = store.RoomRecordStore(db, enabled=True)
    await s.submit(root, key, "create", by=OWNER, at=AT, request_id=f"req_create_{key}", approvers=APPROVERS,
                   args={"ops": OPS, "reason": "the kitchen", "placeIds": list(place_ids)})
    if approve:
        await s.submit(root, key, "approve", by=OWNER, at=LATER, request_id=f"req_approve_{key}", approvers=APPROVERS,
                       args={"version": 1, "decisions": 1, "reason": "checked"}, identity_verified=verified)
    return db


async def ask(db, background=BG, *, root=ROOT, production=False, enabled=True):
    return await service.lookup_room_for_background(db, root, background, production=production, enabled=enabled)


@pytest.mark.asyncio
async def test_switched_off_nothing_is_read_and_there_is_no_room(bible_faced):
    db = await stored(FakeFirestore())
    reads = db.reads
    for production in (False, True):
        found = await ask(db, enabled=False, production=production)
        assert (found["state"], found["why"], found["room"], found["background"], found["candidates"]) == (
            "not_approved", lookup.ROOM_RECORDS_OFF, None, None, [])
        assert await service.approved_room_for_background(db, ROOT, BG, production=production, enabled=False) is None
    assert db.reads == reads


@pytest.mark.asyncio
async def test_the_switch_decides_by_default_and_defaults_off(bible_faced, monkeypatch):
    from app.config import get_settings

    db = await stored(FakeFirestore())
    reads = db.reads
    monkeypatch.delenv("RC4_ROOM_RECORDS_ENABLED", raising=False)
    get_settings.cache_clear()
    try:
        assert await service.approved_room_for_background(db, ROOT, BG, production=False) is None
        assert db.reads == reads
        monkeypatch.setenv("RC4_ROOM_RECORDS_ENABLED", "true")
        get_settings.cache_clear()
        assert (await service.approved_room_for_background(db, ROOT, BG, production=False))["roomKey"] == "room_kitchen"
        found = await service.lookup_room_for_background(db, ROOT, BG, production=False)
        assert (found["state"], found["room"]["roomKey"]) == ("approved", "room_kitchen")
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_production_has_no_default():
    with pytest.raises(TypeError):
        await service.approved_room_for_background(FakeFirestore(), ROOT, BG, enabled=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await service.lookup_room_for_background(FakeFirestore(), ROOT, BG, enabled=True)  # type: ignore[call-arg]


@pytest.mark.asyncio
@pytest.mark.parametrize(("root", "background", "why"), [
    ("series/s1", BG, lookup.SERIES_GATE_CLOSED), ("projects/p1/x", BG, lookup.ROOT), ("projects/", BG, lookup.ROOT),
    (None, BG, lookup.ROOT), (ROOT, "CHAR:L_KITCHEN", lookup.NOT_A_BACKGROUND), (ROOT, None, lookup.NOT_A_BACKGROUND),
])
async def test_a_refused_root_or_background_reads_nothing(bible_faced, root, background, why):
    db = await stored(FakeFirestore())
    reads = db.reads
    found = await ask(db, background, root=root)
    assert (found["state"], found["why"], found["room"]) == ("not_approved", why, None)
    assert found["background"] == (None if why == lookup.NOT_A_BACKGROUND else "L_KITCHEN")
    assert db.reads == reads


@pytest.mark.asyncio
async def test_the_stored_v1_room_is_not_approved_for_a_background():
    db = await stored(FakeFirestore())
    found = await ask(db)
    assert (found["why"], found["candidates"]) == (lookup.WALL_CONVENTION, ["room_kitchen"])
    assert await service.approved_room_for_background(db, ROOT, BG, production=False, enabled=True) is None


@pytest.mark.asyncio
async def test_the_stored_room_is_the_stores_own_k4_read(bible_faced):
    db = await stored(await stored(FakeFirestore(), "room_hall", ("L_HALL",)))
    room = await service.approved_room_for_background(db, ROOT, BG, production=False, enabled=True)
    k4 = await store.RoomRecordStore(db, enabled=True).approved_room(ROOT, "room_kitchen")
    assert room == {**k4, "wallConvention": lookup.BIBLE_FACED, "background": REF}
    assert (await service.approved_room_for_background(db, ROOT, "BG:L_HALL", production=False,
                                                       enabled=True))["roomKey"] == "room_hall"


@pytest.mark.asyncio
async def test_the_lookup_only_reads(bible_faced):
    db = await stored(await stored(FakeFirestore(), "room_hall", ("L_HALL",), approve=False))
    before, commits, attempts = db.snapshot(), db.commits, db.attempts
    found = await ask(ReadOnlyFirestore(db))
    assert found["state"] == "approved"
    for background in ("BG:L_HALL", "BG:L_NOWHERE"):
        assert (await ask(ReadOnlyFirestore(db), background))["why"] == lookup.NO_ROOM
    assert db.snapshot() == before and (db.commits, db.attempts) == (commits, attempts)


@pytest.mark.asyncio
async def test_production_and_ambiguity_through_the_store(bible_faced):
    db = await stored(FakeFirestore())
    assert (await ask(db, production=True))["why"] == lookup.BEFORE_VERIFIED
    await stored(db, "room_kitchen_new", verified=True)
    found = await ask(db, production=True)
    assert (found["why"], found["candidates"]) == (lookup.AMBIGUOUS, ["room_kitchen", "room_kitchen_new"])


@pytest.mark.asyncio
async def test_another_projects_rooms_are_not_read(bible_faced):
    db = await stored(FakeFirestore(), root="projects/p2")
    assert (await ask(db))["why"] == lookup.NO_ROOM
    assert (await ask(db, root="projects/p2"))["state"] == "approved"


@pytest.mark.asyncio
async def test_a_document_that_is_not_a_room_key_is_a_broken_record(bible_faced):
    db = await stored(FakeFirestore())
    db.write(f"{ROOT}/roomRecords/Not-A-Key", {"schema": rooms.HEAD_SCHEMA})
    found = await ask(db)
    assert (found["why"], found["candidates"]) == (lookup.BROKEN_RECORD, ["Not-A-Key"])


@pytest.mark.asyncio
async def test_a_record_copied_under_another_key_is_a_broken_record(bible_faced):
    db = await stored(FakeFirestore())
    for path, data in list(db.docs.items()):
        if path.startswith(f"{ROOT}/roomRecords/room_kitchen") and "/requests/" not in path:
            db.write(path.replace("room_kitchen", "room_copy", 1), data)
    found = await ask(db)
    assert (found["why"], found["candidates"]) == (lookup.BROKEN_RECORD, ["room_copy"])


@pytest.mark.asyncio
async def test_a_tampered_stored_record_is_a_broken_record(bible_faced):
    db = await stored(FakeFirestore())
    path = f"{ROOT}/roomRecords/room_kitchen/versions/1"
    doc = copy.deepcopy(db.docs[path])
    doc["content"]["placeIds"] = [REF, "L_HALL"]
    db.write(path, doc)
    assert (await ask(db))["why"] == lookup.BROKEN_RECORD


@pytest.mark.asyncio
async def test_too_many_records_is_not_read_record_by_record(bible_faced, monkeypatch):
    db = await stored(await stored(FakeFirestore(), "room_hall", ("L_HALL",)))
    monkeypatch.setattr(service, "MAX_RECORDS", 2)
    assert (await ask(db))["state"] == "approved"
    monkeypatch.setattr(service, "MAX_RECORDS", 1)
    reads = db.reads
    assert (await ask(db))["why"] == lookup.TOO_MANY
    assert db.reads == reads + 1  # the listing only


def test_the_record_limit_is_two_hundred():
    assert service.MAX_RECORDS == 200


class _Failing:
    """A Firestore whose reads fail at ``where``: the listing or a record's history."""

    def __init__(self, db, where):
        self._db, self._where = db, where

    def collection(self, path):
        if self._where == "list" or (self._where == "history" and path.endswith(("/versions", "/decisions"))):
            raise RuntimeError("read failed")
        return self._db.collection(path)

    def document(self, path):
        if self._where == "head":
            raise RuntimeError("read failed")
        return self._db.document(path)


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["list", "head", "history"])
async def test_a_read_that_fails_is_no_room_and_is_logged_never_raised(bible_faced, where, caplog):
    db = await stored(FakeFirestore())
    with caplog.at_level(logging.WARNING, logger=service.__name__):
        found = await ask(_Failing(db, where))
        assert await service.approved_room_for_background(_Failing(db, where), ROOT, BG, production=False,
                                                          enabled=True) is None
    assert (found["state"], found["why"], found["background"]) == ("not_approved", lookup.READ_FAILED, REF)
    assert any("could not be read" in r.getMessage() and r.exc_info for r in caplog.records)


@pytest.mark.asyncio
async def test_a_record_removed_between_listing_and_reading_is_no_room(bible_faced):
    db = await stored(FakeFirestore())

    class Vanishing:
        def collection(self, path):
            return db.collection(path)

        def document(self, path):
            if path == f"{ROOT}/roomRecords/room_kitchen":
                return FakeFirestore().document(path)  # gone by the time it is read
            return db.document(path)

    assert (await ask(Vanishing()))["why"] == lookup.NO_ROOM

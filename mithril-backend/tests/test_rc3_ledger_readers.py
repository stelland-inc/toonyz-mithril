"""RC4 SA-P4 N2-1a-3b-1: the transactional readers a guarded condition write decides on (D-3b-2, D-3b1-1, D-3b1-4).

Everything is read inside the write's own transaction: the project (owner checked there, never taken from the client),
the earlier episodes (the same answer as ``earlier_projects()`` in every parity case, with the W1 gate on and off),
the identity index (the same as ``entity_index()``; missing documents read as empty, malformed ones and failed reads
refuse), and every condition entry of the earlier episodes and this one (keyless legacy entries included, later
episodes never), annotated as the resolver reads them. Offline: an in-memory Firestore, no real client, no service."""

from __future__ import annotations

import copy

import pytest
from google.api_core.exceptions import PermissionDenied

from app.core import rc3_ledger
from app.core import story_entities as se
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

OWNER = "u-owner"


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    converter = fs.IdConverterService.__new__(fs.IdConverterService)
    converter.db = db
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: converter)  # for entity_index(), the reference
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    settings = fs.get_settings()

    def gates(timeline=False, registry="off"):
        monkeypatch.setattr(settings, "rc3_story_timeline_enabled", timeline)
        monkeypatch.setattr(settings, "rc3_entity_registry_mode", registry)

    gates()
    return service, db, gates


def project(db, pid, *, series="s1", predecessor=None, owner=OWNER):
    data = {"ownerId": owner, "name": pid.upper()}
    if series:
        data["seriesId"] = series
    if predecessor:
        data["predecessorId"] = predecessor
    db.put(f"projects/{pid}", data)


def chain(db, *ids, series="s1"):
    previous = None
    for pid in ids:
        project(db, pid, series=series, predecessor=previous)
        previous = pid


async def in_txn(db, fn):
    return await fake.async_transactional(db)(fn)(db.transaction())


async def snapshot(service, db, pid, actor=OWNER, **kwargs):
    return await in_txn(db, lambda t: service._read_condition_snapshot(t, pid, actor, **kwargs))


async def earlier_in(service, db, pid):
    async def fn(transaction):
        doc = (await db.document(f"projects/{pid}").get(transaction=transaction)).to_dict() or {}
        return await service._earlier_projects_in(transaction, pid, doc, doc.get("seriesId") or None, fs._LedgerReads())

    return await in_txn(db, fn)


# --- the earlier episodes: parity with earlier_projects() --------------------------------------------------------------


def _chain(db):
    chain(db, "e1", "e2", "e3")
    return "e3"


def _w1(db):
    chain(db, "e1", "e2", "e3")
    for pid, n in (("e1", 1), ("e3", 2), ("e2", 3)):
        db.put(f"series/s1/episodes/{pid}", {"order": n})
    return "e3"


def _cycle(db):
    project(db, "e1", predecessor="e3")
    project(db, "e2", predecessor="e1")
    project(db, "e3", predecessor="e2")
    return "e3"


def _fork(db):
    chain(db, "e1", "e2")
    project(db, "e3", predecessor="e1")
    return "e3"


def _cross_series(db):
    project(db, "x9", series="s2")
    project(db, "e2", predecessor="x9")
    project(db, "e3", predecessor="e2")
    return "e3"


def _missing_predecessor(db):
    project(db, "e1")
    project(db, "e3", predecessor="e2")  # e2 was never stored
    return "e3"


def _deleted_episode(db):
    chain(db, "e1", "e3")
    for pid, n in (("gone", 1), ("e1", 2), ("e3", 3)):
        db.put(f"series/s1/episodes/{pid}", {"order": n})  # "gone" has a number but no project any more
    return "e3"


def _moved_in(db):
    chain(db, "e1", "e2")
    project(db, "e3", predecessor="e2")  # e3 has just joined s1
    project(db, "x1", series="s9")
    return "e3"


def _moved_out(db):
    chain(db, "e1", "e2")
    project(db, "e3", series=None, predecessor="e2")  # left the series, kept its link
    return "e3"


def _later_episode(db):
    chain(db, "e1", "e2", "e3")
    return "e2"


def _first_episode(db):
    chain(db, "e1", "e2", "e3")
    return "e1"


def _empty_series(db):
    project(db, "e3")
    return "e3"


SHAPES = {"chain": (_chain, ["e2", "e1"]), "w1": (_w1, None), "cycle": (_cycle, ["e2", "e1"]),
          "fork": (_fork, ["e1"]), "cross_series": (_cross_series, ["e2"]),
          "missing_predecessor": (_missing_predecessor, []), "deleted_episode": (_deleted_episode, ["e1"]),
          "moved_in": (_moved_in, ["e2", "e1"]), "moved_out": (_moved_out, []),
          "later_episode": (_later_episode, ["e1"]), "first_episode": (_first_episode, []),
          "empty_series": (_empty_series, [])}


@pytest.mark.parametrize("timeline", [False, True])
@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.asyncio
async def test_the_earlier_episodes_are_exactly_earlier_projects(env, shape, timeline):
    service, db, gates = env
    gates(timeline=timeline)
    build, expected = SHAPES[shape]
    pid = build(db)
    reference = await service.earlier_projects(pid)
    earlier, view = await earlier_in(service, db, pid)
    assert earlier == reference
    if expected is not None:
        assert earlier == expected
    assert (view is not None) is (timeline and bool((await service.get_project(pid) or {}).get("seriesId")))
    context = await snapshot(service, db, pid)
    assert list(context.earlier) == reference and context.rank == ss.ranks_from_nearest(reference)


@pytest.mark.asyncio
async def test_the_w1_order_decides_when_the_gate_is_on(env):
    service, db, gates = env
    pid = _w1(db)
    assert (await earlier_in(service, db, pid))[0] == ["e2", "e1"]  # off: the chain
    gates(timeline=True)
    assert (await earlier_in(service, db, pid))[0] == ["e1"]  # on: the PD's numbers (e2 is episode 3, later)


@pytest.mark.asyncio
async def test_the_chain_stops_at_its_limit_as_before(env):
    service, db, _ = env
    chain(db, *[f"p{i:03d}" for i in range(205)])
    reference = await service.earlier_projects("p204")
    assert len(reference) == 200 and (await earlier_in(service, db, "p204"))[0] == reference


@pytest.mark.asyncio
async def test_a_malformed_predecessor_link_is_refused(env):
    service, db, _ = env
    project(db, "e3", predecessor=7)
    with pytest.raises(LedgerFactRefused) as info:
        await earlier_in(service, db, "e3")
    assert (info.value.code, info.value.status) == ("heal_context_invalid", 409)


# --- identity: parity with entity_index() and annotate_facts() --------------------------------------------------------------


def character(name, *ids, kind="CHARACTER"):
    return {"name": name, "type": kind, "variants": [{"id": i} for i in ids]}


def identity_series(db):
    chain(db, "e1", "e2", "e3")
    db.put("projects/e1/idConverter/data", {"glossary": [character("Mira", "C_MIRA_E1"),
                                                         character("Alley", "L_ALLEY", kind="LOCATION"),
                                                         character("sword", "I_SWORD", kind="ITEM")]})
    db.put("projects/e2/idConverter/data", {"glossary": [character("Mira", "C_MIRA"),
                                                         character("sword", "I_SWORD_2", kind="ITEM")]})
    db.put("projects/e3/idConverter/data", {"glossary": [character("Mira", "C_MIRA_NOW"),
                                                         character("Alley", "L_ALLEY_3", kind="LOCATION")]})
    db.put("series/s1/characterRegistry/map", {"nameAliases": {}, "nameSplits": {}})
    db.put("series/s1/placeRegistry/map", {"nameAliases": {}})
    db.put("series/s1/itemRegistry/map", {"names": {"sword": "sword"}})


async def index_in(service, db, pid):
    async def fn(transaction):
        doc = (await db.document(f"projects/{pid}").get(transaction=transaction)).to_dict() or {}
        reads = fs._LedgerReads()
        _, view = await service._earlier_projects_in(transaction, pid, doc, doc.get("seriesId"), reads)
        return await service._identity_index_in(transaction, doc.get("seriesId"), view, reads)

    return await in_txn(db, fn)


@pytest.mark.parametrize("timeline", [False, True])
@pytest.mark.asyncio
async def test_the_identity_index_is_exactly_entity_index(env, timeline):
    service, db, gates = env
    gates(timeline=timeline, registry="on")
    identity_series(db)
    for pid, n in (("e2", 1), ("e1", 2), ("e3", 3)):  # a W1 order unlike the IDs' order
        db.put(f"series/s1/episodes/{pid}", {"order": n})
    index = await index_in(service, db, "e3")
    assert index == await service.entity_index("e3")
    assert index["projects"] == (["e2", "e1", "e3"] if timeline else ["e1", "e2", "e3"])  # ordered as entity_index
    keys = index["keys"]
    assert keys["e1"]["C_MIRA_E1"] == keys["e2"]["C_MIRA"] == keys["e3"]["C_MIRA_NOW"]  # one character
    assert keys["e1"]["L_ALLEY"].startswith("L:") and keys["e1"]["I_SWORD"].startswith("I:")  # a place, an item
    assert keys["e1"]["I_SWORD"] == keys["e2"]["I_SWORD_2"]  # a confirmed item crosses episodes


@pytest.mark.asyncio
async def test_missing_identity_documents_read_as_empty_as_entity_index_reads_them(env):
    service, db, gates = env
    gates(registry="on")
    chain(db, "e1", "e2", "e3")
    db.put("projects/e1/idConverter/data", {"glossary": [character("Mira", "C_MIRA_E1")]})
    db.put("projects/e2/idConverter/data", {"other": 1})  # no glossary field
    assert await index_in(service, db, "e3") == await service.entity_index("e3")


@pytest.mark.parametrize(("path", "data"), [
    ("projects/e1/idConverter/data", {"glossary": {"Mira": "C_MIRA_E1"}}),
    ("projects/e1/idConverter/data", {"glossary": ["C_MIRA_E1"]}),
    ("series/s1/characterRegistry/map", {"nameAliases": ["mira"]}),
    ("series/s1/characterRegistry/map", {"nameSplits": {"e2": "mira"}}),
    ("series/s1/itemRegistry/map", {"names": "sword"}),
])
@pytest.mark.asyncio
async def test_malformed_identity_data_is_refused(env, path, data):
    service, db, gates = env
    gates(registry="on")
    identity_series(db)
    db.put(path, data)
    with pytest.raises(LedgerFactRefused) as info:
        await snapshot(service, db, "e3")
    assert (info.value.code, info.value.status) == ("heal_context_invalid", 409) and info.value.detail["reason"]


@pytest.mark.parametrize("failing", ["series/s1/characterRegistry", "projects/e1/idConverter",
                                     "projects/e2/rc3Ledger", "projects/e2", "series/s1/rc3LedgerGuards"])
@pytest.mark.asyncio
async def test_a_failed_read_is_never_read_as_empty(env, failing):
    service, db, gates = env
    gates(registry="on")
    identity_series(db)
    db.fail_reads[failing] = PermissionDenied("denied")
    with pytest.raises(PermissionDenied):
        await snapshot(service, db, "e3")


@pytest.mark.asyncio
async def test_with_registry_mode_off_no_identity_document_is_read(env):
    service, db, gates = env
    identity_series(db)
    for prefix in ("series/s1/characterRegistry", "series/s1/placeRegistry", "series/s1/itemRegistry",
                   "projects/e1/idConverter", "projects/e2/idConverter", "projects/e3/idConverter"):
        db.fail_reads[prefix] = PermissionDenied("must not be read")
    db.put("projects/e1/rc3Ledger/arm", {"attribute": "condition", "entityId": "C_MIRA_E1", "value": "injured"})
    for mode in ("off", "shadow"):
        gates(registry=mode)
        context = await snapshot(service, db, "e3")
        assert context.index is None and "entityKey" not in context.entries[0]


@pytest.mark.asyncio
async def test_no_service_is_called_inside_the_transaction(env, monkeypatch):
    service, db, gates = env
    gates(registry="on")
    identity_series(db)

    def no_service():
        raise AssertionError("the ID converter service was called")

    monkeypatch.setattr(fs, "get_id_converter_service", no_service)
    assert (await snapshot(service, db, "e3")).index["seriesId"] == "s1"


# --- the condition entries: parity with list_earlier_ledger() -----------------------------------------------------------------


def ledger_series(db):
    identity_series(db)
    project(db, "e4", predecessor="e3")  # a later episode
    db.put("projects/e1/rc3Ledger/arm", {"attribute": "condition", "entityId": "C_MIRA_E1", "key": "cond:left arm cut",
                                         "value": "injured", "detail": "left arm cut", "status": "approved",
                                         "validFrom": {"sceneId": "S01", "shotId": None}})
    db.put("projects/e1/rc3Ledger/legacy", {"attribute": "condition", "entityId": "C_MIRA_E1", "value": "injured",
                                            "status": "approved", "validFrom": {"sceneId": "S02"}})  # keyless
    db.put("projects/e1/rc3Ledger/coat", {"attribute": "outfit", "entityId": "C_MIRA_E1", "value": "a coat",
                                          "status": "approved", "validFrom": {"sceneId": "S01"}})
    db.put("projects/e2/rc3Ledger/blind", {"attribute": "condition", "entityId": "C_MIRA", "key": "vision",
                                           "value": "blind", "permanence": "permanent", "status": "approved",
                                           "validFrom": {"sceneId": "S03"}})
    db.put("projects/e2/rc3Ledger/maybe", {"attribute": "condition", "entityId": "C_MIRA", "key": "cond:cut lip",
                                           "value": "injured", "status": "proposed", "validFrom": {"sceneId": "S04"}})
    db.put("projects/e3/rc3Ledger/heal", {"attribute": "condition", "entityId": "C_MIRA_NOW",
                                          "key": "heal:unresolved", "value": "healed", "status": "proposed",
                                          "cause": {"verb": "heal"}, "validFrom": {"sceneId": "S07", "shotId": "SH3"}})
    db.put("projects/e4/rc3Ledger/later", {"attribute": "condition", "entityId": "C_MIRA", "key": "cond:later",
                                           "value": "injured", "status": "approved", "validFrom": {"sceneId": "S01"}})


@pytest.mark.parametrize("registry", ["off", "on"])
@pytest.mark.asyncio
async def test_the_condition_entries_are_list_earlier_ledgers_then_this_episodes(env, registry):
    service, db, gates = env
    gates(registry=registry)
    ledger_series(db)
    context = await snapshot(service, db, "e3")
    earlier = [e for e in await service.list_earlier_ledger("e3") if e["attribute"] == "condition"]
    if registry == "on":
        earlier = se.annotate_facts(earlier, await service.entity_index("e3"), "e3")  # as world_state annotates
    assert list(context.entries[:len(earlier)]) == earlier
    assert [(e["entryId"], e.get("projectId")) for e in context.entries] == [
        ("blind", "e2"), ("maybe", "e2"), ("arm", "e1"), ("legacy", "e1"), ("heal", None)]
    assert "key" not in context.entries[3]  # the keyless legacy entry, as stored
    assert context.entries[1]["status"] == "proposed"  # read as stored: the resolver filters
    if registry == "on":
        assert context.entries[4]["entityKey"] == context.entries[2]["entityKey"]  # this episode's, annotated too


@pytest.mark.asyncio
async def test_the_entries_feed_the_heal_decision_as_the_resolver_reads_them(env):
    service, db, gates = env
    gates(registry="on")
    ledger_series(db)
    heal = (await db.document("projects/e3/rc3Ledger/heal").get()).to_dict()
    context = await snapshot(service, db, "e3", subject_entry=heal)
    out = rc3_ledger.heal_candidates(list(context.entries), context.rank, "e3", context.subject, staging=True)
    assert [(c["key"], c["eligible"]) for c in out["candidates"]] == [
        ("cond:left arm cut", True), ("injury", True), ("vision", False)]  # never the proposal, never e4's
    assert out["suggested"] is None


@pytest.mark.asyncio
async def test_the_snapshot_is_deterministic_and_shares_nothing_with_the_store(env):
    service, db, gates = env
    gates(registry="on")
    ledger_series(db)
    stored = copy.deepcopy(db.docs)
    first, second = await snapshot(service, db, "e3"), await snapshot(service, db, "e3")
    assert first.entries == second.entries and first.index == second.index and first.rank == second.rank
    first.entries[0]["value"] = "CHANGED"
    first.project["ownerId"] = "CHANGED"
    assert db.docs == stored and (await snapshot(service, db, "e3")).entries == second.entries


# --- the snapshot: owner, project, guard and what it reads (D-3b1-4) ------------------------------------------------------------


@pytest.mark.asyncio
async def test_only_the_projects_owner_reads_a_writable_snapshot(env):
    service, db, _ = env
    chain(db, "e1")
    project(db, "nobody", owner=None)
    with pytest.raises(LedgerFactRefused) as info:
        await snapshot(service, db, "e1", actor="u-someone-else")
    assert (info.value.code, info.value.status) == ("forbidden", 403)
    with pytest.raises(LedgerFactRefused) as ownerless:
        await snapshot(service, db, "nobody")
    assert ownerless.value.code == "forbidden"
    with pytest.raises(LedgerFactRefused) as missing:
        await snapshot(service, db, "ghost")
    assert (missing.value.code, missing.value.status) == ("not_found", 404)


@pytest.mark.parametrize(("pid", "actor"), [("e1", ""), ("e1", None), ("e1", 3), ("a/b", OWNER), ("", OWNER)])
@pytest.mark.asyncio
async def test_the_actor_and_project_are_checked(env, pid, actor):
    service, db, _ = env
    chain(db, "e1")
    with pytest.raises(TypeError):
        await snapshot(service, db, pid, actor=actor)


@pytest.mark.parametrize("series", [7, "s/1"])
@pytest.mark.asyncio
async def test_a_malformed_series_is_refused(env, series):
    service, db, _ = env
    db.put("projects/e1", {"ownerId": OWNER, "seriesId": series})
    with pytest.raises(LedgerFactRefused) as info:
        await snapshot(service, db, "e1")
    assert (info.value.code, info.value.status) == ("heal_context_invalid", 409)


@pytest.mark.asyncio
async def test_without_facts_only_the_project_and_the_guard_are_read(env):
    service, db, _ = env
    ledger_series(db)
    db.fail_reads["projects/e1/rc3Ledger"] = PermissionDenied("not read without facts")
    context = await snapshot(service, db, "e3", with_facts=False)
    assert (context.earlier, context.entries, context.index, context.rank, context.reads) == ((), (), None, {}, 2)
    assert (context.series_id, context.guard.scope, context.guard.exists, context.owner_uid) == (
        "s1", "series", False, OWNER)


@pytest.mark.asyncio
async def test_the_snapshot_carries_the_guard_and_never_writes(env):
    service, db, _ = env
    ledger_series(db)
    project(db, "solo", series=None)
    db.put("series/s1/rc3LedgerGuards/conditions", {
        "schema": 1, "scope": "series", "scopeId": "s1", "revision": 4, "updatedAt": "t", "updatedByUid": OWNER,
        "lastWrite": {"op": "fact_create", "projectId": "e1", "entryId": "arm"}})
    writes = db.writes
    context = await snapshot(service, db, "e3")
    assert (context.guard.exists, context.guard.revision, context.guard.ref.path) == (
        True, 4, "series/s1/rc3LedgerGuards/conditions")
    solo = await snapshot(service, db, "solo")
    assert (solo.series_id, solo.guard.scope, solo.guard.ref.path, solo.earlier) == (
        None, "project", "projects/solo/rc3LedgerGuards/conditions", ())
    assert db.writes == writes and context.reads > solo.reads > 0


@pytest.mark.asyncio
async def test_the_subject_entry_is_annotated_like_the_entries_and_copied(env):
    service, db, gates = env
    ledger_series(db)
    heal = (await db.document("projects/e3/rc3Ledger/heal").get()).to_dict()
    before = copy.deepcopy(heal)
    off = await snapshot(service, db, "e3", subject_entry=heal)
    assert off.subject == heal and off.subject is not heal and "entityKey" not in off.subject
    gates(registry="on")
    on = await snapshot(service, db, "e3", subject_entry=heal)
    assert on.subject["entityKey"] == on.entries[2]["entityKey"] and heal == before

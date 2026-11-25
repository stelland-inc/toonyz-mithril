"""RC4 SA-P4 N2-1a-3b-3b: ``set_episode_order_guarded``, the PD's episode order in one transaction with the series'
condition guard (D-3b3-5, U-6 to U-11).

The project the PD acted from is read first and its stored series must be the requested one; the guard is that
series'. The series' projects and its stored order are read next; every listed project must be in the series. Only then
are the episodes written (1..n, ``status: pd``, ``setBy``, ``setByUid``, ``setAt``), the unlisted numbers removed and
the guard updated (``episode_order``, no entry), all in one commit. No owner check (the existing policy). An unchanged
order is still written. Every refusal and every malformed call writes nothing. Offline: the in-memory Firestore with
phantom protection and missing-read conflicts off, so nothing here shows what real Firestore does on a phantom."""

from __future__ import annotations

import google.cloud.firestore_v1 as firestore_v1
import pytest
from google.api_core.exceptions import ServiceUnavailable

from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

OWNER = "u-owner"
ACTOR = {"uid": OWNER, "name": "PD Kim"}
RIVAL = {"uid": "u-rival", "name": "PD Lee"}
GUARD = "series/s1/rc3LedgerGuards/conditions"
EPISODES = ("series", "s1", "episodes")


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def docs(db):
    """Every stored document, copied as the fake copies them (the SDK's sentinels kept as they are)."""
    return fake._copy(db.docs)


def episodes(db, series="s1"):
    return {parts[-1]: data for parts, data in docs(db).items()
            if len(parts) == 4 and parts[:3] == ("series", series, "episodes")}


def guard_doc(revision=1, *, op="entry_update", project="ep1", entry="arm", **changes):
    return {"schema": 1, "scope": "series", "scopeId": "s1", "revision": revision, "updatedAt": "earlier",
            "updatedByUid": "u-before", "lastWrite": {"op": op, "projectId": project, "entryId": entry}, **changes}


def written(order, actor=ACTOR):
    return {"order": order, "status": "pd", "setBy": actor["name"], "setByUid": actor["uid"],
            "setAt": firestore_v1.SERVER_TIMESTAMP}


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    db.put("projects/ep1", {"ownerId": OWNER, "seriesId": "s1", "name": "One"})
    db.put("projects/ep2", {"ownerId": OWNER, "seriesId": "s1", "predecessorId": "ep1", "name": "Two"})
    db.put("projects/ep3", {"ownerId": "u-other", "seriesId": "s1", "name": "Three"})
    db.put("projects/lone", {"ownerId": OWNER, "name": "Lone"})
    db.put("projects/away", {"ownerId": OWNER, "seriesId": "s2", "name": "Away"})
    db.put("series/s1/episodes/ep1", {"order": 1, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put("series/s1/episodes/old", {"order": 2, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put("series/s2/episodes/away", {"order": 1, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put("projects/ep1/rc3Ledger/arm", {"attribute": "condition", "entityId": "C_A", "value": "injured",
                                          "key": "cond:left arm cut", "detail": "left arm cut", "origin": "staging",
                                          "status": "approved", "validFrom": {"sceneId": "S01", "shotId": None}})
    db.put("projects/ep2/rc3Ledger/heal", {"attribute": "condition", "entityId": "C_A", "value": "healed",
                                           "key": ss.UNRESOLVED_HEAL_KEY, "status": "proposed", "permanence": "lasting",
                                           "cause": {"verb": "heal"}, "validFrom": {"sceneId": "S07", "shotId": "SH3"}})
    return service, db


def order(service, ids, actor=ACTOR, project="ep1", series="s1"):
    return service.set_episode_order_guarded(series, ids, actor, project)


def recording(monkeypatch, db):
    """Every read and every queued write of the transactions ``db`` hands out, in order."""
    events: list[tuple] = []
    real = db.transaction

    def transaction():
        txn = real()
        for kind in ("create", "set", "update", "delete"):
            method = getattr(txn, kind)

            def record(ref, *args, _method=method, _kind=kind, **kwargs):
                events.append((_kind, ref.path))
                return _method(ref, *args, **kwargs)

            setattr(txn, kind, record)
        before = txn.before_read

        def read(_before=before):
            _before()
            events.append(("read",))

        txn.before_read = read
        return txn

    monkeypatch.setattr(db, "transaction", transaction)
    return events


# --- the writes -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_listed_projects_become_episodes_1_to_n_and_the_rest_are_removed(env):
    service, db = env
    before = docs(db)
    assert await order(service, ["ep2", "ep1", "ep3"]) is None
    assert episodes(db) == {"ep2": written(1), "ep1": written(2), "ep3": written(3)}  # "old" is removed
    after = docs(db)
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    assert changed == {(*EPISODES, "ep1"), (*EPISODES, "ep2"), (*EPISODES, "ep3"), (*EPISODES, "old"),
                       ("series", "s1", "rc3LedgerGuards", "conditions")}  # nothing else: no ledger, no other series


@pytest.mark.asyncio
async def test_a_missing_guard_is_created_for_the_series_at_revision_1(env):
    service, db = env
    await order(service, ["ep1", "ep2"])
    assert db.get(GUARD) == {
        "schema": 1, "scope": "series", "scopeId": "s1", "revision": 1, "updatedAt": firestore_v1.SERVER_TIMESTAMP,
        "updatedByUid": OWNER, "lastWrite": {"op": "episode_order", "projectId": "ep1", "entryId": None}}
    assert db.get("projects/ep1/rc3LedgerGuards/conditions") is None  # the series' guard, never the project's


@pytest.mark.asyncio
async def test_an_existing_guard_moves_to_its_next_revision(env):
    service, db = env
    db.put(GUARD, guard_doc(4))
    await order(service, ["ep1"])
    assert db.get(GUARD) == {**guard_doc(4), "revision": 5, "updatedAt": firestore_v1.SERVER_TIMESTAMP,
                             "updatedByUid": OWNER,
                             "lastWrite": {"op": "episode_order", "projectId": "ep1", "entryId": None}}


@pytest.mark.asyncio
async def test_the_project_acted_from_is_recorded_and_need_not_be_listed(env):
    service, db = env
    await order(service, ["ep1", "ep2"], project="ep3")
    assert db.get(GUARD)["lastWrite"] == {"op": "episode_order", "projectId": "ep3", "entryId": None}
    assert set(episodes(db)) == {"ep1", "ep2"}


@pytest.mark.asyncio
async def test_a_non_owner_is_accepted_as_the_existing_policy_has_it(env):
    service, db = env
    stranger = {"uid": "u-stranger", "name": "Someone"}
    await order(service, ["ep3", "ep1"], actor=stranger)  # owns none of the projects (U-6)
    assert episodes(db) == {"ep3": written(1, stranger), "ep1": written(2, stranger)}
    assert db.get(GUARD)["updatedByUid"] == "u-stranger"


@pytest.mark.asyncio
async def test_no_fact_is_read(env):
    service, db = env
    for prefix in ("projects/ep1/rc3Ledger", "projects/ep2/rc3Ledger", "projects/ep3/rc3Ledger"):
        db.fail_reads[prefix] = RuntimeError(f"{prefix} was read")  # the ledger facts are never read (U-6)
    await order(service, ["ep1", "ep2"])
    assert set(episodes(db)) == {"ep1", "ep2"}


@pytest.mark.asyncio
async def test_an_unchanged_order_is_written_again(env):
    service, db = env
    await order(service, ["ep1", "ep2"])
    writes, commits = db.writes, db.commits
    await order(service, ["ep1", "ep2"], actor=RIVAL)  # the same order, saved again by another PD (U-11)
    assert db.commits == commits + 1 and db.writes == writes + 3  # both episodes and the guard
    assert episodes(db) == {"ep1": written(1, RIVAL), "ep2": written(2, RIVAL)}
    assert db.get(GUARD)["revision"] == 2 and db.get(GUARD)["updatedByUid"] == "u-rival"


@pytest.mark.asyncio
async def test_every_read_comes_before_the_first_write_and_the_guard_is_written_last(env, monkeypatch):
    service, db = env
    events = recording(monkeypatch, db)
    await order(service, ["ep2", "ep1"])
    assert events == [("read",)] * 4 + [  # the project, the guard, the series' projects, its stored order
        ("set", "series/s1/episodes/ep2"), ("set", "series/s1/episodes/ep1"), ("delete", "series/s1/episodes/old"),
        ("create", GUARD)]


# --- refusals --------------------------------------------------------------------------------------------------------------


REFUSALS = [
    ("nope", "s1", ["ep1"], 404, "not_found", "No such project", {}),
    ("lone", "s1", ["ep1"], 409, "no_series", "The project is not in a series", {}),
    ("away", "s1", ["ep1"], 409, "series_changed", "The project is no longer in this series", {}),
    ("ep1", "s2", ["away"], 409, "series_changed", "The project is no longer in this series", {}),
    ("ep1", "s1", ["ep1", "stranger"], 422, "not_in_series", "Not in this series: stranger",
     {"projectIds": ["stranger"]}),
    ("ep1", "s1", ["zz", "ep1", "away", "aa"], 422, "not_in_series", "Not in this series: zz, away, aa",
     {"projectIds": ["zz", "away", "aa"]}),
    ("ep1", "s1", ["old"], 422, "not_in_series", "Not in this series: old", {"projectIds": ["old"]}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize(("project", "series", "ids", "status", "code", "message", "detail"), REFUSALS)
async def test_a_refusal_writes_nothing(env, monkeypatch, guarded, project, series, ids, status, code, message, detail):
    service, db = env
    if guarded:
        db.put(GUARD, guard_doc(3))
    before, commits = docs(db), db.commits
    events = recording(monkeypatch, db)
    with pytest.raises(LedgerFactRefused) as refused:
        await order(service, ids, project=project, series=series)
    assert (refused.value.status, refused.value.code, refused.value.message, refused.value.detail) == (
        status, code, message, detail)
    assert docs(db) == before and db.commits == commits
    assert not [e for e in events if e[0] != "read"]  # no write was ever queued


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["s1/x", {"id": "s1"}, ["s1"], 7, "S1"])
async def test_a_malformed_or_other_stored_series_is_a_series_change(env, stored):
    service, db = env
    db.put("projects/odd", {"ownerId": OWNER, "seriesId": stored})
    before = docs(db)
    with pytest.raises(LedgerFactRefused) as refused:
        await order(service, ["ep1"], project="odd")
    assert (refused.value.status, refused.value.code) == (409, "series_changed")
    assert docs(db) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["", None, 0, []])
async def test_an_empty_stored_series_is_no_series(env, stored):
    service, db = env
    db.put("projects/odd", {"ownerId": OWNER, "seriesId": stored})
    with pytest.raises(LedgerFactRefused) as refused:
        await order(service, ["ep1"], project="odd")
    assert (refused.value.status, refused.value.code) == (409, "no_series")


# --- the contract (TypeError, before any transaction) -------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("series", "ids", "actor", "project"), [
    ("s1", ["ep1"], None, "ep1"), ("s1", ["ep1"], {}, "ep1"), ("s1", ["ep1"], "u-owner", "ep1"),
    ("s1", ["ep1"], {"uid": OWNER}, "ep1"), ("s1", ["ep1"], {"name": "PD Kim"}, "ep1"),
    ("s1", ["ep1"], {"uid": "", "name": "PD Kim"}, "ep1"), ("s1", ["ep1"], {"uid": OWNER, "name": ""}, "ep1"),
    ("s1", ["ep1"], {"uid": 7, "name": "PD Kim"}, "ep1"), ("s1", ["ep1"], [("uid", OWNER), ("name", "x")], "ep1"),
    ("", ["ep1"], ACTOR, "ep1"), ("s/1", ["ep1"], ACTOR, "ep1"), (None, ["ep1"], ACTOR, "ep1"), (1, ["ep1"], ACTOR, "ep1"),
    ("s1", ["ep1"], ACTOR, ""), ("s1", ["ep1"], ACTOR, "a/b"), ("s1", ["ep1"], ACTOR, None),
    ("s1", [], ACTOR, "ep1"), ("s1", "ep1", ACTOR, "ep1"), ("s1", ("ep1",), ACTOR, "ep1"), ("s1", None, ACTOR, "ep1"),
    ("s1", {"ep1"}, ACTOR, "ep1"), ("s1", {"ep1": 1}, ACTOR, "ep1"), ("s1", ["ep1", "ep1"], ACTOR, "ep1"),
    ("s1", ["ep1", ""], ACTOR, "ep1"), ("s1", ["ep1", "a/b"], ACTOR, "ep1"), ("s1", [None], ACTOR, "ep1"),
    ("s1", [1], ACTOR, "ep1"), ("s1", [["ep1"]], ACTOR, "ep1"),
])
async def test_a_malformed_call_is_a_type_error_before_any_transaction(env, series, ids, actor, project):
    service, db = env
    before = docs(db)
    with pytest.raises(TypeError):
        await service.set_episode_order_guarded(series, ids, actor, project)
    assert db.attempts == 0 and docs(db) == before


@pytest.mark.asyncio
async def test_the_list_is_copied_before_the_transaction(env):
    service, db = env
    ids = ["ep1", "ep2"]
    db.put(GUARD, guard_doc(1))

    def tamper(attempt):
        ids.append("ep3")  # the caller changes its list, and a rival forces the attempt to run again
        db.put(GUARD, guard_doc(7))

    db.once(tamper)
    await order(service, ids)
    assert db.attempts == 2 and set(episodes(db)) == {"ep1", "ep2"}


# --- atomicity, contention and the guard ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_commit_leaves_nothing_written(env):
    service, db = env
    db.put(GUARD, guard_doc(2))
    before = docs(db)
    db.commit_errors[db.attempts] = ServiceUnavailable("the commit failed")
    with pytest.raises(ServiceUnavailable):
        await order(service, ["ep2", "ep1"])
    assert docs(db) == before


@pytest.mark.asyncio
async def test_a_rival_order_write_is_retried_on_and_the_last_writer_wins(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    db.once(lambda attempt: order(service, ["ep3"], actor=RIVAL, project="ep2"))
    await order(service, ["ep1", "ep2"])
    assert db.attempts == 3  # this attempt, the rival's, and this one again on the rival's order
    assert episodes(db) == {"ep1": written(1), "ep2": written(2)}  # the rival's ep3 removed by the re-read
    assert db.get(GUARD)["revision"] == 3
    assert db.get(GUARD)["lastWrite"] == {"op": "episode_order", "projectId": "ep1", "entryId": None}


@pytest.mark.asyncio
async def test_a_rival_ledger_decision_in_the_series_makes_the_order_retry(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    db.once(lambda attempt: service.decide_ledger_entry("ep1", "arm", ACTOR, lambda e: {"detail": "rival"}))
    await order(service, ["ep2", "ep1"])
    assert db.attempts == 3
    assert db.get("projects/ep1/rc3Ledger/arm")["detail"] == "rival"
    assert episodes(db) == {"ep2": written(1), "ep1": written(2)}
    assert db.get(GUARD)["revision"] == 3 and db.get(GUARD)["lastWrite"]["op"] == "episode_order"


@pytest.mark.asyncio
async def test_a_rival_heal_approval_in_a_sibling_episode_makes_the_order_retry(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    db.once(lambda attempt: service.approve_ledger_heal("ep2", "heal", "cond:left arm cut", ACTOR))
    await order(service, ["ep1", "ep2"])
    assert db.attempts == 3
    assert db.get("projects/ep2/rc3Ledger/heal")["status"] == "approved"
    assert db.get(GUARD)["revision"] == 3 and db.get(GUARD)["lastWrite"]["op"] == "episode_order"


@pytest.mark.asyncio
async def test_an_order_write_makes_a_rival_ledger_decision_retry(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    db.once(lambda attempt: order(service, ["ep2", "ep1"], actor=RIVAL))
    result = await service.decide_ledger_entry("ep1", "arm", ACTOR, lambda e: {"detail": "deep"})
    assert result["changed"] and db.attempts == 3
    assert episodes(db) == {"ep2": written(1, RIVAL), "ep1": written(2, RIVAL)}
    assert db.get(GUARD)["revision"] == 3 and db.get(GUARD)["lastWrite"]["op"] == "entry_update"


@pytest.mark.asyncio
async def test_a_legacy_order_write_to_a_read_episode_makes_the_order_retry(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    # The unguarded set_episode_order (U-4) commits a number for an episode this transaction read.
    db.once(lambda attempt: db.put("series/s1/episodes/old", {"order": 9, "status": "pd", "setBy": "Legacy",
                                                               "setAt": "now"}))
    await order(service, ["ep1", "ep2"])
    assert db.attempts == 2  # the episode read in the transaction changed: read again, then committed
    assert episodes(db) == {"ep1": written(1), "ep2": written(2)}
    assert db.get(GUARD)["revision"] == 2


@pytest.mark.asyncio
async def test_a_rival_creating_the_missing_guard_is_retried_once(env):
    service, db = env
    db.once(lambda attempt: db.put(GUARD, guard_doc(1, updatedByUid="u-rival")))  # only the guard: a create race
    await order(service, ["ep1"])
    assert db.get(GUARD)["revision"] == 2 and db.get(GUARD)["lastWrite"]["op"] == "episode_order"
    assert episodes(db) == {"ep1": written(1)}


@pytest.mark.asyncio
async def test_exhausted_retries_are_ledger_busy_and_write_nothing(env):
    service, db = env
    db.put(GUARD, guard_doc(1))
    before = episodes(db)
    db.between = lambda attempt: db.put(GUARD, guard_doc(10 + attempt))  # a rival on every attempt
    with pytest.raises(LedgerFactRefused) as refused:
        await order(service, ["ep2", "ep1"])
    db.between = None
    assert (refused.value.status, refused.value.code) == (503, "ledger_busy")
    assert episodes(db) == before and db.get(GUARD)["lastWrite"]["op"] == "entry_update"


@pytest.mark.asyncio
@pytest.mark.parametrize(("changes", "reason"), [
    ({"schema": 2}, "schema"), ({"scope": "project"}, "scope"), ({"scopeId": "s2"}, "scopeId"),
    ({"revision": 0}, "revision"), ({"revision": True}, "revision"),
    ({"lastWrite": {"op": "rewrite", "projectId": "ep1", "entryId": None}}, "fields"), ({"updatedByUid": ""}, "fields"),
])
async def test_a_malformed_guard_is_refused_and_never_repaired(env, changes, reason):
    service, db = env
    db.put(GUARD, {**guard_doc(3), **changes})
    before = docs(db)
    with pytest.raises(LedgerFactRefused) as refused:
        await order(service, ["ep1"])
    assert (refused.value.status, refused.value.code) == (503, "ledger_guard_invalid")
    assert refused.value.detail == {"reason": reason, "scope": "series", "scopeId": "s1"}
    assert docs(db) == before

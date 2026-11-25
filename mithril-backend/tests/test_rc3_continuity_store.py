"""RC4 SA-P4 P4-E E3d-2: the continuity calibration store in Firestore (owner decisions D-1, D-5 to D-12, E2-1 to
E2-6; acceptance E2-AC1 to E2-AC6).

The store's methods on ``Rc3RunService`` run against ``tests/rc4_calibration_firestore``, an in-memory Firestore: no
real client is ever built (``get_db`` refuses in every test), and nothing here reaches a network."""

from __future__ import annotations

import pytest
from google.api_core.exceptions import AlreadyExists

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_state_review as rs
from app.services import firestore as fs
from tests import rc4_calibration_firestore as fake
from tests.test_rc3_continuity_calibration import answered, item

S1, S2 = cal.S1, cal.S2
T0, T1, T2 = "2026-11-16T10:00:00+00:00", "2026-11-17T10:00:00+00:00", "2026-11-18T10:00:00+00:00"
V4 = {"stateValidationSummary": {"status": "review"}, "directionDigest": "dd"}
RECORD = "rc3Calibration/continuityEnforcement"


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


@pytest.fixture
def db():
    return fake.FakeFirestore()


@pytest.fixture
def store(db, monkeypatch):
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.transactional())
    return service


def run(coro):
    import asyncio

    return asyncio.run(coro)


def label(n, rules=("CT23",), accepted=True, at=T0, source="sandbox", direction="d"):
    it = answered(item(list(rules), answers=list(cal.ANSWERS)), "accept_staged" if accepted else "keep_inherited",
                  at=at, answerId=f"a{n}")
    it = {**it, "id": f"i{n}", "answer": {**it["answer"], "itemId": f"i{n}"}}
    return cal.label_doc(it, project_id="p", run_id="r", direction_id=direction, source=source)


def labels(count, rules=("CT23",), accepted=0, at=T0, start=0):
    return [label(start + n, rules, n < accepted, at) for n in range(count)]


# --- E2-AC1: the scan -------------------------------------------------------------------------------------------------


def _directions(db):
    db.put("projects/p2/rc3Runs/r9/directions/d3", V4)
    db.put("projects/p1/rc3Runs/r1/directions/d2", {"status": "ready"})  # not v4
    db.put("projects/p1/rc3Runs/r1/directions/d1", V4)
    db.put("projects/p1/rc3Runs/r2/directions/d0", V4)
    db.put("series/s/directions/x", V4)  # another "directions" collection
    db.put("projects/p1/rc3Runs/r1/directions/d1/directions/z", V4)  # deeper: not a run's direction
    db.put("projects/p1/rc3Runs/r1", {"status": "done"})
    db.put("projects/p1/rc3Runs/r2", {"status": "done"})
    db.put("projects/p2/rc3Runs/r9", {"status": "done"})


def test_the_global_scan_keeps_only_v4_directions_of_runs_in_path_order(db, store):
    _directions(db)
    rows = run(store.iter_v4_directions())
    assert [row[:3] for row in rows] == [("p1", "r1", "d1"), ("p1", "r2", "d0"), ("p2", "r9", "d3")]
    assert all(row[3] == V4 for row in rows)
    assert db.reads == 6  # one read per "directions" document the group holds


def test_the_project_scan_walks_its_runs_with_no_collection_group(db, store, monkeypatch):
    _directions(db)
    monkeypatch.setattr(db, "collection_group", lambda name: pytest.fail("a scoped scan needs no collection group"))
    rows = run(store.iter_v4_directions("p1"))
    assert [row[:3] for row in rows] == [("p1", "r1", "d1"), ("p1", "r2", "d0")]
    assert run(store.iter_v4_directions("p3")) == []


# --- E2-AC2: labels ---------------------------------------------------------------------------------------------------


def test_labels_are_written_once_changed_or_removed_only_as_needed(db, store):
    docs = labels(30, accepted=7)
    assert run(store.sync_continuity_labels(docs)) == {"put": 30, "deleted": 0, "unchanged": 0}
    assert db.under("continuityLabels") == {d["key"]: d for d in docs}
    writes = db.writes
    assert run(store.sync_continuity_labels(docs)) == {"put": 0, "deleted": 0, "unchanged": 30}
    assert db.writes == writes and db.commits == 1  # idempotent: the second run writes nothing
    changed = [*docs[:29]]
    changed[0] = label(0, accepted=False)  # a change of mind
    db.put(f"continuityLabels/{'f' * 64}", {"stale": True})  # a label no longer derived
    assert run(store.sync_continuity_labels(changed)) == {"put": 1, "deleted": 2, "unchanged": 28}
    assert db.under("continuityLabels") == {d["key"]: d for d in changed}


def test_labels_are_written_in_batches_of_at_most_400(db, store):
    run(store.sync_continuity_labels(labels(950)))
    assert db.batch_sizes == [400, 400, 150] and len(db.under("continuityLabels")) == 950


@pytest.mark.parametrize("bad", ["synthetic", "unknown source", "another key", "an extra field", "a missing field",
                                 "twice"])
def test_a_label_that_is_not_a_stored_label_refuses_the_whole_sync(db, store, bad):
    docs = labels(3)
    if bad == "synthetic":
        docs[1] = label(1, source="synthetic")
    elif bad == "unknown source":
        docs[1] = {**docs[1], "source": "staging"}
    elif bad == "another key":
        docs[1] = {**docs[1], "key": docs[2]["key"].replace("a", "b", 1) if "a" in docs[2]["key"] else "0" * 64}
    elif bad == "an extra field":
        docs[1] = {**docs[1], "roomApproval": "draft"}
    elif bad == "a missing field":
        docs[1] = {k: v for k, v in docs[1].items() if k != "at"}
    else:
        docs[2] = docs[1]
    with pytest.raises(ValueError):
        run(store.sync_continuity_labels(docs))
    assert db.writes == 0 and db.commits == 0


def test_a_failed_batch_reports_its_progress_and_the_next_run_completes_it(db, store):
    docs = labels(950)
    db.fail_at_commit = 2
    with pytest.raises(fs.ContinuityWriteError) as failed:
        run(store.sync_continuity_labels(docs))
    assert (failed.value.written, failed.value.pending) == (400, 550) and len(db.under("continuityLabels")) == 400
    db.fail_at_commit = None
    assert run(store.sync_continuity_labels(docs)) == {"put": 550, "deleted": 0, "unchanged": 400}
    assert run(store.sync_continuity_labels(docs))["put"] == 0 and len(db.under("continuityLabels")) == 950


def test_the_label_fields_are_label_doc_s():
    assert set(label(1)) == fs.LABEL_FIELDS


# --- E2-AC3: aggregates -----------------------------------------------------------------------------------------------


def test_aggregates_are_synced_like_labels(db, store):
    docs = labels(20, accepted=5) + labels(10, ("CT07",), 2, start=100)
    aggregates = cal.aggregates(docs, None)
    assert set(next(iter(aggregates.values()))) == fs.AGGREGATE_FIELDS
    assert run(store.sync_continuity_aggregates(aggregates)) == {"put": 2, "deleted": 0, "unchanged": 0}
    assert db.under("continuityCalibration") == aggregates
    assert run(store.sync_continuity_aggregates(aggregates))["put"] == 0
    db.put("continuityCalibration/CT25", {"ruleId": "CT25"})  # a rule no longer derived
    only = {"CT23": aggregates["CT23"]}
    assert run(store.sync_continuity_aggregates(only)) == {"put": 0, "deleted": 2, "unchanged": 1}
    assert db.under("continuityCalibration") == only


@pytest.mark.parametrize("rule", ["ct23", "CT/23", "", "1CT", "CT 23"])
def test_a_rule_id_that_is_not_plain_is_refused(db, store, rule):
    aggregates = cal.aggregates(labels(20, accepted=5), None)
    with pytest.raises(ValueError):
        run(store.sync_continuity_aggregates({rule: {**aggregates["CT23"], "ruleId": rule}}))
    assert db.writes == 0


@pytest.mark.parametrize("change", [{"ruleId": "CT07"}, {"note": 1}, "missing"])
def test_a_calibration_record_not_in_its_shape_is_refused(db, store, change):
    good = cal.aggregates(labels(20, accepted=5), None)["CT23"]
    bad = {k: v for k, v in good.items() if k != "rate"} if change == "missing" else {**good, **change}
    with pytest.raises(ValueError):
        run(store.sync_continuity_aggregates({"CT23": bad}))
    assert db.writes == 0


# --- E2-AC4: the enforcement record and its history ----------------------------------------------------------------


def calibrate(docs, at=T1):
    return lambda current: cal.calibrate(current, docs, at=at, owner_uid="owner-1", operator="ops")


def test_the_first_change_writes_revision_1_and_its_history_together(db, store):
    record, history = run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    assert record["revision"] == 1 and db.get(RECORD) == record
    assert db.get(f"{RECORD}/history/000001") == history and history["revision"] == 1
    assert db.transactions_committed == 1
    # E3c reads it as an "ok" snapshot with the same rule at S1.
    stored = run(store.get_continuity_enforcement())
    snapshot, stages = rs.staging_enforcement(stored, T2)
    assert snapshot["status"] == "ok" and stages == {"CT23": S1}


def test_a_return_to_s2_is_the_next_revision_with_the_next_history_entry(db, store):
    run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    record, history = run(store.save_continuity_enforcement(1, lambda current: cal.return_to_s2(
        current, "CT23", at=T2, owner_uid="owner-1", operator="ops", reason="the staged zones were wrong")))
    assert record["revision"] == 2 and record["rules"]["CT23"]["stage"] == S2
    assert db.get(f"{RECORD}/history/000002") == history
    assert [h["revision"] for h in run(store.list_continuity_history())] == [2, 1]
    assert [h["revision"] for h in run(store.list_continuity_history(1))] == [2]


@pytest.mark.parametrize("expect", [1, 5])
def test_an_unexpected_revision_is_a_conflict_with_nothing_written(db, store, expect):
    with pytest.raises(fs.ContinuityConflictError):
        run(store.save_continuity_enforcement(expect, calibrate(labels(20, accepted=5))))
    assert db.docs == {} and db.writes == 0
    run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    with pytest.raises(fs.ContinuityConflictError):
        run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=6), at=T2)))
    assert db.get(RECORD)["revision"] == 1


@pytest.mark.parametrize("expect", [-1, True, "1", None])
def test_the_expected_revision_is_a_count(db, store, expect):
    with pytest.raises(ValueError):
        run(store.save_continuity_enforcement(expect, calibrate(labels(20, accepted=5))))


def test_an_invalid_stored_record_is_refused_never_replaced(db, store):
    db.put(RECORD, {"version": 1, "rules": {"CT23": {"stage": "S1"}}})  # E3c reads it; this store did not write it
    before = dict(db.docs)
    with pytest.raises(cal.EnforcementError):
        run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    assert db.docs == before


def test_no_change_writes_nothing(db, store):
    assert run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=4)))) is None
    assert db.docs == {} and db.transactions_committed == 1 and db.writes == 0


@pytest.mark.parametrize("wrong", ["invalid record", "skipped revision", "history of another revision"])
def test_a_proposed_change_is_validated_before_anything_is_written(db, store, wrong):
    def decide(current):
        record, history = cal.calibrate(current, labels(20, accepted=5), at=T1, owner_uid="owner-1", operator="ops")
        if wrong == "invalid record":
            record = {**record, "note": "x"}
        elif wrong == "skipped revision":
            record, history = {**record, "revision": 2}, {**history, "revision": 2}
        else:
            history = {**history, "revision": 7}
        return record, history

    with pytest.raises((cal.EnforcementError, ValueError)):
        run(store.save_continuity_enforcement(0, decide))
    assert db.docs == {}


def test_history_is_create_only_and_its_failure_keeps_the_record_unwritten(db, store):
    db.put(f"{RECORD}/history/000001", {"revision": 1, "note": "already there"})
    with pytest.raises(AlreadyExists):
        run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    assert db.get(RECORD) is None and db.get(f"{RECORD}/history/000001") == {"revision": 1, "note": "already there"}


def test_a_retried_transaction_decides_again_and_writes_once(db, store, monkeypatch):
    retry = fake.transactional(attempts=2)
    monkeypatch.setattr(fs.firestore, "async_transactional", retry)
    decided = []
    base = calibrate(labels(20, accepted=5))

    def decide(current):
        decided.append(current)
        return base(current)

    record, _history = run(store.save_continuity_enforcement(0, decide))
    assert retry.calls == [0, 1] and len(decided) == 2 and db.transactions_committed == 1
    assert db.get(RECORD) == record and len(db.under(f"{RECORD}/history")) == 1


def test_a_retry_that_finds_another_change_is_a_conflict(db, store, monkeypatch):
    other = cal.calibrate(None, labels(20, ("CT07",), 6, start=500), at=T0, owner_uid="owner-2", operator="ops")

    def concurrent():
        db.put(RECORD, other[0])
        db.put(f"{RECORD}/history/000001", other[1])

    monkeypatch.setattr(fs.firestore, "async_transactional", fake.transactional(attempts=2, between=concurrent))
    with pytest.raises(fs.ContinuityConflictError):
        run(store.save_continuity_enforcement(0, calibrate(labels(20, accepted=5))))
    assert db.get(RECORD) == other[0]  # the other change stands; ours wrote nothing


# --- E2-AC6: no real client ---------------------------------------------------------------------------------------------


def test_the_store_under_test_is_the_in_memory_fake(store):
    assert isinstance(store.db, fake.FakeFirestore)
    with pytest.raises(AssertionError, match="real Firestore"):
        fs.get_db()

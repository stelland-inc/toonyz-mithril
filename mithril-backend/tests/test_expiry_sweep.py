"""Handoff open item: replay keys and start claims expire, without waiting for a Firestore TTL policy."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import expiry_sweep

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


class FakeDb:
    """Collections of {id: doc}; supports where(field, "<", value).limit(n).stream() and reference.delete()."""

    def __init__(self, data, fail_on=None):
        self.data = data
        self.fail_on = fail_on
        self.queries = []

    def collection(self, name):
        db = self

        class Query:
            def __init__(self, field=None, value=None, n=None):
                self.field, self.value, self.n = field, value, n

            def where(self, field, op, value):
                assert op == "<"
                return Query(field, value, self.n)

            def limit(self, n):
                return Query(self.field, self.value, n)

            async def stream(self):
                db.queries.append((name, self.field, self.n))
                if db.fail_on == name:
                    raise RuntimeError("read failed")
                rows = [(k, v) for k, v in db.data.get(name, {}).items() if v.get(self.field) and v[self.field] < self.value]
                for doc_id, _ in rows[: self.n]:

                    async def delete(doc_id=doc_id):
                        del db.data[name][doc_id]

                    yield SimpleNamespace(reference=SimpleNamespace(delete=delete))

        return Query()


@pytest.mark.asyncio
async def test_only_records_past_their_expiry_are_deleted():
    db = FakeDb({
        "idempotency_keys": {"old": {"expireAt": NOW - timedelta(minutes=1)}, "new": {"expireAt": NOW + timedelta(hours=1)}},
        "rc3_start_claims": {"old": {"expireAt": NOW - timedelta(days=2)}, "none": {"claimedAt": NOW}},
    })
    assert await expiry_sweep.sweep(NOW, db) == {"idempotency_keys": 1, "rc3_start_claims": 1}
    assert set(db.data["idempotency_keys"]) == {"new"} and set(db.data["rc3_start_claims"]) == {"none"}
    assert db.queries == [("idempotency_keys", "expireAt", 200), ("rc3_start_claims", "expireAt", 200)]


@pytest.mark.asyncio
async def test_at_most_one_batch_per_run():
    db = FakeDb({"idempotency_keys": {str(i): {"expireAt": NOW - timedelta(seconds=1)} for i in range(250)}})
    assert (await expiry_sweep.sweep(NOW, db))["idempotency_keys"] == expiry_sweep.BATCH
    assert len(db.data["idempotency_keys"]) == 50


@pytest.mark.asyncio
async def test_an_error_stops_the_sweep_and_is_never_raised():
    db = FakeDb({"idempotency_keys": {"old": {"expireAt": NOW - timedelta(minutes=1)}}}, fail_on="idempotency_keys")
    assert await expiry_sweep.sweep(NOW, db) == {}


@pytest.mark.asyncio
async def test_the_cleanup_task_runs_the_sweep_with_the_durable_runtime_off(monkeypatch):
    from app.config import get_settings
    from app.workers import tasks

    ran = []

    async def sweep(now=None, db=None):
        ran.append(True)
        return {}

    monkeypatch.setattr(expiry_sweep, "sweep", sweep)
    monkeypatch.setattr(get_settings(), "rc3_durable_runtime_enabled", False)
    fn = getattr(tasks.cleanup_stale_jobs, "original_func", tasks.cleanup_stale_jobs)
    assert (await fn())["cleaned"] == 0
    assert ran == [True]


# --- an expired replay key is no claim -------------------------------------------------------------------------------


class Ref:
    def __init__(self, doc, conflict=False):
        self.doc, self.conflict, self.updated = doc, conflict, None

    async def create(self, data):
        from google.api_core.exceptions import AlreadyExists

        raise AlreadyExists("there")

    async def get(self):
        return SimpleNamespace(exists=self.doc is not None, to_dict=lambda: self.doc, update_time="t1")

    async def update(self, data, option=None):
        from google.api_core.exceptions import FailedPrecondition

        if self.conflict:
            raise FailedPrecondition("moved")
        self.updated = (data, option)


def patch_db(monkeypatch, ref):
    import app.services.firestore as firestore

    db = SimpleNamespace(
        collection=lambda name: SimpleNamespace(document=lambda doc_id: ref),
        write_option=lambda **kw: kw,
    )
    monkeypatch.setattr(firestore, "get_db", lambda: db)


@pytest.mark.asyncio
async def test_a_live_replay_key_still_refuses(monkeypatch):
    from app.core.idempotency import firestore_claim

    patch_db(monkeypatch, Ref({"expireAt": NOW + timedelta(hours=3)}))
    assert await firestore_claim("k", {"createdAt": NOW, "expireAt": NOW + timedelta(days=1)}) is False


@pytest.mark.asyncio
async def test_an_expired_replay_key_is_taken_over_once(monkeypatch):
    from app.core.idempotency import firestore_claim

    ref = Ref({"expireAt": NOW - timedelta(minutes=1)})
    patch_db(monkeypatch, ref)
    data = {"createdAt": NOW, "expireAt": NOW + timedelta(days=1)}
    assert await firestore_claim("k", data) is True
    assert ref.updated == (data, {"last_update_time": "t1"})

    raced = Ref({"expireAt": NOW - timedelta(minutes=1)}, conflict=True)
    patch_db(monkeypatch, raced)
    assert await firestore_claim("k", data) is False


def test_a_start_claim_carries_its_expiry():
    from app.services import rc3_running_guard as guard

    assert guard.CLAIM_EXPIRE_AFTER == timedelta(days=1)
    source = open(guard.__file__).read()
    assert source.count('"expireAt": now + CLAIM_EXPIRE_AFTER') == 3

"""RLM PoC P2-10: the reset gives the same data every time and only ever wipes a local emulator."""

import pytest

from scripts import rlm_poc_reset as R


def test_seed_is_the_same_every_time_and_starts_with_no_memory():
    docs = R.seed()
    assert R.digest(docs) == R.digest(R.seed())
    assert len(docs) == 1 + 8 * 3
    assert not any("rc3" in path for path in docs)  # no ledger, runs or end state
    assert docs["projects/rlm-poc-ep02"]["predecessorId"] == "rlm-poc-ep01"
    assert docs["projects/rlm-poc-ep01/chapter/data"]["content"]


@pytest.mark.parametrize("host", ["", "firestore.googleapis.com:443", "10.0.0.5:8096"])
def test_anything_but_a_local_emulator_is_refused(monkeypatch, host):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", host)
    with pytest.raises(SystemExit):
        R.main()


@pytest.mark.parametrize("url", ["redis://10.0.0.5:6379", "rediss://user:pw@redis.example.com:6380/0"])
def test_a_shared_redis_is_refused_before_anything_is_wiped(monkeypatch, url):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8096")
    monkeypatch.setenv("REDIS_URL", url)
    wiped = []
    monkeypatch.setattr(R, "clear", wiped.append)
    monkeypatch.setattr(R, "flush_redis", wiped.append)
    with pytest.raises(SystemExit) as refused:
        R.main()
    assert wiped == [] and "pw" not in str(refused.value)


class _Ref:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def set(self, data):
        self.db.docs[self.path] = dict(data)

    def get(self):
        data = self.db.docs.get(self.path)
        return type("Snap", (), {"exists": data is not None, "to_dict": lambda _: dict(data)})()

    def collections(self):
        return self.db.children(self.path + "/")


class _Col:
    def __init__(self, db, prefix):
        self.db, self.prefix = db, prefix

    def list_documents(self):
        ids = {p[len(self.prefix):].split("/")[0] for p in self.db.docs if p.startswith(self.prefix)}
        return [_Ref(self.db, self.prefix + i) for i in sorted(ids)]


class _Db:
    def __init__(self):
        self.docs = {}

    def document(self, path):
        return _Ref(self, path)

    def children(self, prefix):
        names = {p[len(prefix):].split("/")[0] for p in self.docs if p.startswith(prefix)}
        return [_Col(self, f"{prefix}{n}/") for n in sorted(names)]

    def collections(self):
        return self.children("")


def test_reset_twice_leaves_identical_data_after_a_run_wrote_some(monkeypatch, capsys):
    from google.cloud import firestore

    db = _Db()
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8096")
    monkeypatch.setattr(firestore, "Client", lambda **_: db)
    monkeypatch.setattr(R, "clear", lambda host: db.docs.clear())
    queue = ["a job left by the run"]
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379")
    monkeypatch.setattr(R, "flush_redis", lambda url: queue.clear())
    R.main()
    first = dict(db.docs)
    db.document("projects/rlm-poc-ep01/rc3Ledger/e1").set({"value": "written by a run"})
    R.main()
    assert db.docs == first and queue == []
    one, two = capsys.readouterr().out.splitlines()
    assert one == two

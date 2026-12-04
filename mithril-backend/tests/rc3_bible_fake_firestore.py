"""An in-process Firestore for the RC4 E2-2 transaction and route tests (Q11: no emulator, no network).

It is driven by the **real** ``google.cloud.firestore.async_transactional`` retry loop: ``FakeTransaction`` has the
attributes and hooks that loop calls (``_max_attempts``, ``_read_only``, ``_id``, ``_clean_up``, ``_begin``,
``_commit``, ``_rollback``). Semantics, close to Firestore's:

- writes staged in a transaction are applied only by ``_commit``, all together; a rollback discards them;
- ``_commit`` raises ``Aborted`` when a document or collection the transaction read changed since it was read (the
  library then retries the whole function), or when ``abort_commits`` asks for it;
- a staged ``create`` of a document that exists fails the commit with ``AlreadyExists``;
- ``fail_on_write`` raises while a chosen write is staged, to prove nothing partial is written;
- ``before_commit`` runs once, just before the next commit's checks, to interleave a competing writer.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Awaitable, Callable
from typing import Any

from google.api_core import exceptions as gexc


class FakeSnapshot:
    def __init__(self, path: str, data: dict[str, Any] | None):
        self.path, self.id = path, path.rsplit("/", 1)[-1]
        self.exists = data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data)


class FakeDocRef:
    def __init__(self, db: FakeFirestore, path: str):
        self.db, self.path, self.id = db, path.strip("/"), path.strip("/").rsplit("/", 1)[-1]

    async def get(self, transaction: FakeTransaction | None = None) -> FakeSnapshot:
        self.db.reads += 1
        if transaction is not None:
            transaction.read_docs[self.path] = self.db.versions.get(self.path, 0)
        return FakeSnapshot(self.path, self.db.docs.get(self.path))


class FakeQuery:
    def __init__(self, db: FakeFirestore, parent: str, flt: Any = None, count: int | None = None):
        self.db, self.parent, self.flt, self.count = db, parent.strip("/"), flt, count

    def where(self, filter: Any) -> FakeQuery:  # noqa: A002 (Firestore's keyword)
        return FakeQuery(self.db, self.parent, filter, self.count)

    def limit(self, count: int) -> FakeQuery:
        """Firestore's ``limit``: at most ``count`` documents, in the fake's (path) order."""
        return FakeQuery(self.db, self.parent, self.flt, count)

    def _matches(self, data: dict[str, Any]) -> bool:
        if self.flt is None:
            return True
        assert self.flt.op_string == "==", "the fake supports equality filters only"
        return data.get(self.flt.field_path) == self.flt.value

    async def stream(self, transaction: FakeTransaction | None = None):
        self.db.reads += 1
        members = self.db.children(self.parent)
        if transaction is not None:
            transaction.read_collections[self.parent] = frozenset(members)
            for path in members:
                transaction.read_docs[path] = self.db.versions.get(path, 0)
        given = 0
        for path in sorted(members):
            data = self.db.docs[path]
            if self.count is not None and given >= self.count:
                return
            if self._matches(data):
                given += 1
                yield FakeSnapshot(path, data)


class FakeCollection(FakeQuery):
    pass


class FakeTransaction:
    """What ``_AsyncTransactional`` drives. Writes are staged and applied atomically by ``_commit``."""

    _ids = itertools.count(1)

    def __init__(self, db: FakeFirestore, max_attempts: int = 5):
        self.db, self._max_attempts, self._read_only = db, max_attempts, False
        self._id: bytes | None = None
        self._clean_up()

    def _clean_up(self) -> None:
        self.writes: list[tuple[str, str, dict[str, Any]]] = []
        self.read_docs: dict[str, int] = {}
        self.read_collections: dict[str, frozenset[str]] = {}
        self._id = None

    async def _begin(self, retry_id: bytes | None = None) -> None:
        self._id = f"txn-{next(self._ids)}".encode()
        self.db.attempts += 1

    def _stage(self, op: str, ref: FakeDocRef, data: dict[str, Any]) -> None:
        self.db.staged += 1
        if self.db.fail_on_write is not None and self.db.staged == self.db.fail_on_write:
            raise RuntimeError(f"injected failure while staging write {self.db.staged} ({op} {ref.path})")
        self.writes.append((op, ref.path, copy.deepcopy(data)))

    def create(self, ref: FakeDocRef, data: dict[str, Any]) -> None:
        self._stage("create", ref, data)

    def set(self, ref: FakeDocRef, data: dict[str, Any], merge: bool = False) -> None:
        assert not merge, "the Bible API writes whole documents"
        self._stage("set", ref, data)

    async def _commit(self) -> list[Any]:
        hook, self.db.before_commit = self.db.before_commit, None
        if hook is not None:
            await hook()
        if self.db.abort_commits > 0:
            self.db.abort_commits -= 1
            raise gexc.Aborted("injected contention")
        changed = [p for p, v in self.read_docs.items() if self.db.versions.get(p, 0) != v]
        changed += [c for c, members in self.read_collections.items() if frozenset(self.db.children(c)) != members]
        if changed:
            raise gexc.Aborted(f"read data changed since it was read: {sorted(changed)[:3]}")
        for op, path, _ in self.writes:
            if op == "create" and path in self.db.docs:
                raise gexc.AlreadyExists(f"{path} already exists")
        for _op, path, data in self.writes:  # all or nothing: every check passed
            self.db.write(path, data)
        self.db.commits += 1
        written, self.writes = self.writes, []
        return written

    async def _rollback(self) -> None:
        self.db.rollbacks += 1
        self.writes = []


class FakeFirestore:
    def __init__(self, docs: dict[str, dict[str, Any]] | None = None):
        self.docs: dict[str, dict[str, Any]] = {}
        self.versions: dict[str, int] = {}
        for path, data in (docs or {}).items():
            self.write(path, data)
        self.reads = self.attempts = self.commits = self.rollbacks = self.staged = 0
        self.abort_commits = 0
        self.fail_on_write: int | None = None
        self.before_commit: Callable[[], Awaitable[None]] | None = None

    def write(self, path: str, data: dict[str, Any]) -> None:
        path = path.strip("/")
        self.docs[path] = copy.deepcopy(data)
        self.versions[path] = self.versions.get(path, 0) + 1

    def children(self, parent: str) -> list[str]:
        parent = parent.strip("/")
        return [p for p in self.docs if p.rsplit("/", 1)[0] == parent]

    def document(self, path: str) -> FakeDocRef:
        return FakeDocRef(self, path)

    def collection(self, path: str) -> FakeCollection:
        return FakeCollection(self, path)

    def transaction(self, max_attempts: int = 5) -> FakeTransaction:
        return FakeTransaction(self, max_attempts)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self.docs)

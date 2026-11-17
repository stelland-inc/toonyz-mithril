"""An in-memory Firestore for the continuity calibration store (RC4 SA-P4 P4-E E3d-2). Never a real client.

Documents are kept by path tuple. It offers what the store uses: collection and collection-group streams, document
``get`` / ``set`` / ``delete`` / ``create`` (``AlreadyExists`` when the document exists), batches (with a failure injected
at a chosen commit), and transactions that write all or nothing (``transactional`` stands in for
``firestore.async_transactional``, with a retry simulated by running the function again). It counts reads, writes and
commits so tests can see that a second identical sync writes nothing."""

from __future__ import annotations

import copy
from typing import Any

from google.api_core.exceptions import AlreadyExists


class Snap:
    def __init__(self, db: FakeFirestore, parts: tuple[str, ...]):
        self.reference = Ref(db, parts)
        self.id = parts[-1]
        self._data = copy.deepcopy(db.docs.get(parts))
        self.exists = parts in db.docs

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data)


class Ref:
    def __init__(self, db: FakeFirestore, parts: tuple[str, ...]):
        self.db, self.parts = db, parts

    @property
    def path(self) -> str:
        return "/".join(self.parts)

    @property
    def id(self) -> str:
        return self.parts[-1]

    def collection(self, name: str) -> Col:
        return Col(self.db, (*self.parts, name))

    async def get(self, transaction: Txn | None = None) -> Snap:
        self.db.reads += 1
        return Snap(self.db, self.parts)

    async def set(self, data: dict) -> None:
        self.db.write(self.parts, data)

    async def delete(self) -> None:
        self.db.remove(self.parts)

    async def create(self, data: dict) -> None:
        if self.parts in self.db.docs:
            raise AlreadyExists(self.path)
        self.db.write(self.parts, data)


class Col:
    def __init__(self, db: FakeFirestore, parts: tuple[str, ...]):
        self.db, self.parts = db, parts

    def document(self, doc_id: str) -> Ref:
        return Ref(self.db, (*self.parts, doc_id))

    async def stream(self):
        # In the order the documents were arranged, not sorted: the store must order its own results.
        for parts in [p for p in self.db.docs if len(p) == len(self.parts) + 1 and p[:-1] == self.parts]:
            self.db.reads += 1
            yield Snap(self.db, parts)


class Group:
    def __init__(self, db: FakeFirestore, name: str):
        self.db, self.name = db, name

    async def stream(self):
        for parts in [p for p in self.db.docs if len(p) >= 2 and len(p) % 2 == 0 and p[-2] == self.name]:
            self.db.reads += 1
            yield Snap(self.db, parts)


class Batch:
    def __init__(self, db: FakeFirestore):
        self.db, self.ops = db, []

    def set(self, ref: Ref, data: dict) -> None:
        self.ops.append(("set", ref.parts, copy.deepcopy(data)))

    def delete(self, ref: Ref) -> None:
        self.ops.append(("delete", ref.parts, None))

    async def commit(self) -> None:
        self.db.commits += 1
        self.db.batch_sizes.append(len(self.ops))
        if self.db.fail_at_commit == self.db.commits:
            raise RuntimeError("injected batch failure")
        for kind, parts, data in self.ops:
            if kind == "set":
                self.db.write(parts, data)
            else:
                self.db.remove(parts)


class Txn:
    def __init__(self, db: FakeFirestore):
        self.db, self.ops = db, []

    def set(self, ref: Ref, data: dict) -> None:
        self.ops.append(("set", ref.parts, copy.deepcopy(data)))

    def create(self, ref: Ref, data: dict) -> None:
        self.ops.append(("create", ref.parts, copy.deepcopy(data)))

    def update(self, ref: Ref, data: dict) -> None:
        self.ops.append(("update", ref.parts, copy.deepcopy(data)))

    def commit(self) -> None:
        # All or nothing: every create is checked before any write is applied.
        for kind, parts, _data in self.ops:
            if kind == "create" and parts in self.db.docs:
                raise AlreadyExists("/".join(parts))
        for kind, parts, data in self.ops:
            self.db.write(parts, data if kind != "update" else {**self.db.docs[parts], **data})
        self.db.transactions_committed += 1


class FakeFirestore:
    def __init__(self):
        self.docs: dict[tuple[str, ...], dict] = {}
        self.reads = self.writes = self.commits = self.transactions_committed = 0
        self.batch_sizes: list[int] = []
        self.fail_at_commit: int | None = None

    def put(self, path: str, data: dict) -> None:
        """Arrange a document (not counted as a write)."""
        self.docs[tuple(path.split("/"))] = copy.deepcopy(data)

    def get(self, path: str) -> dict | None:
        return copy.deepcopy(self.docs.get(tuple(path.split("/"))))

    def under(self, path: str) -> dict[str, dict]:
        """The documents directly in a collection, by ID."""
        parts = tuple(path.split("/"))
        return {p[-1]: copy.deepcopy(d) for p, d in self.docs.items() if len(p) == len(parts) + 1 and p[:-1] == parts}

    def write(self, parts: tuple[str, ...], data: dict) -> None:
        self.docs[parts] = copy.deepcopy(data)
        self.writes += 1

    def remove(self, parts: tuple[str, ...]) -> None:
        self.docs.pop(parts, None)
        self.writes += 1

    def collection(self, name: str) -> Col:
        return Col(self, (name,))

    def collection_group(self, name: str) -> Group:
        return Group(self, name)

    def batch(self) -> Batch:
        return Batch(self)

    def transaction(self) -> Txn:
        return Txn(self)


def transactional(attempts: int = 1, between: Any = None):
    """Stands in for ``firestore.async_transactional``: runs the function ``attempts`` times (a contended transaction is
    retried by Firestore; each earlier attempt's writes are dropped, and ``between`` may change the documents in
    between), then commits the last attempt's writes, all or nothing. Nothing is committed when the function raises."""
    calls: list[int] = []

    def decorator(fn):
        async def run(transaction: Txn):
            result = None
            for n in range(attempts):
                calls.append(n)
                transaction.ops.clear()
                result = await fn(transaction)
                if between is not None and n < attempts - 1:
                    between()
            transaction.commit()
            return result

        return run

    decorator.calls = calls
    return decorator

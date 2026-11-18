"""RC4 SA-P4 N2-1a-3b-1: an in-memory Firestore for the ledger's condition guard and its transactional readers. Never a
real client, never a network.

What it simulates: documents kept by path, each write giving a new version; document, collection and query reads
(``where`` with ``==`` or ``in``; results in document-ID order); transactions that buffer their writes, refuse a read
after a write, check at commit that nothing they read has changed since (else ``Aborted``, retried up to five attempts
as the SDK retries it, then the SDK's own ``ValueError``), and apply all or nothing (``create`` of an existing document:
``AlreadyExists``; ``update`` of a missing one: ``NotFound``; neither is retried, as in the SDK). ``between`` lets a
concurrent writer commit between an attempt's reads and its commit; ``commit_errors`` injects a commit failure;
``fail_reads`` makes a read fail (a failed read is never an empty document). Reads, writes, commits and attempts are
counted.

Deliberately NOT stronger than Firestore's documented guarantees: by default a new document that matches a query a
transaction read is not detected (``phantom_protection=False``), and creating a document a transaction read as missing
is not detected (``missing_reads_conflict=False``); both can be switched on to show a test does not depend on them.
Not simulated at all: lock waits, latency, the limits (270 s, 60 s idle, 10 MiB), indexes, security rules, and what
Firestore really does on a phantom or a missing read (only the documentation or a separately authorized emulator test
can establish those). Stricter than the SDK on one point: a read after a write raises (Firestore's documented rule;
the Python SDK itself does not check it)."""

from __future__ import annotations

import copy
import inspect
from typing import Any

import google.cloud.firestore_v1 as firestore_v1
from google.api_core.exceptions import Aborted, AlreadyExists, NotFound

# The SDK's message when a transaction's retries are exhausted (``_EXCEED_ATTEMPTS_TEMPLATE``).
RETRIES_EXHAUSTED = "Failed to commit transaction in {:d} attempts."


class ReadAfterWrite(Exception):  # noqa: N818 - named for the documented rule it enforces
    """A transaction read a document after it had queued a write."""


def _copy(value: Any) -> Any:
    """A deep copy that keeps the SDK's sentinels as they are, looked up when copying (another test module replaces
    ``SERVER_TIMESTAMP`` for good, so it is never captured at import)."""
    sentinels = (firestore_v1.SERVER_TIMESTAMP, firestore_v1.DELETE_FIELD)
    return copy.deepcopy(value, {id(s): s for s in sentinels})


def _key(path: str | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(path.split("/")) if isinstance(path, str) else tuple(path)


class Snap:
    def __init__(self, db: FakeLedgerFirestore, parts: tuple[str, ...]):
        self.reference = Ref(db, parts)
        self.id = parts[-1]
        self.exists = parts in db.docs
        self._data = _copy(db.docs.get(parts))

    def to_dict(self) -> dict | None:
        return _copy(self._data) if self.exists else None


class Ref:
    def __init__(self, db: FakeLedgerFirestore, parts: tuple[str, ...]):
        self.db, self.parts = db, tuple(parts)

    @property
    def id(self) -> str:
        return self.parts[-1]

    @property
    def path(self) -> str:
        return "/".join(self.parts)

    def collection(self, name: str) -> Col:
        return Col(self.db, (*self.parts, name))

    async def get(self, transaction: Txn | None = None) -> Snap:
        return self.db._read_doc(self.parts, transaction)

    async def create(self, data: dict) -> None:
        self.db._apply([("create", self.parts, _copy(data))])

    async def set(self, data: dict, merge: bool = False) -> None:
        self.db._apply([("set_merge" if merge else "set", self.parts, _copy(data))])

    async def update(self, data: dict) -> None:
        self.db._apply([("update", self.parts, _copy(data))])

    async def delete(self) -> None:
        self.db._apply([("delete", self.parts, None)])


class Query:
    """RC4 SA-P4 N2-3 (T-1) adds, additively: ``>`` (a document without the field, or with None in it, never matches,
    as Firestore orders no missing value), ``select`` (a projection: the documents read are the same) and ``limit``
    (the first ``n`` in document-ID order; Firestore orders an inequality by its field first, which no test here
    depends on: the answer transactions ask only whether a newer direction exists)."""

    def __init__(self, db: FakeLedgerFirestore, parts: tuple[str, ...], filters: tuple = (), limit: int | None = None):
        self.db, self.parts, self.filters, self.limit_count = db, tuple(parts), tuple(filters), limit

    def where(self, field: str | None = None, op: str | None = None, value: Any = None, *, filter: Any = None) -> Query:
        if filter is not None:
            field, op, value = filter.field_path, filter.op_string, filter.value
        if op not in ("==", "in", ">"):
            raise NotImplementedError(f"the fake supports ==, in and >, not {op!r}")
        return Query(self.db, self.parts, (*self.filters, (field, op, value)), self.limit_count)

    def select(self, field_paths: Any) -> Query:
        return Query(self.db, self.parts, self.filters, self.limit_count)

    def limit(self, count: int) -> Query:
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("a limit is a non-negative int")
        return Query(self.db, self.parts, self.filters, count)

    def matches(self, data: dict) -> bool:
        for field, op, value in self.filters:
            if field not in data:
                return False
            if op == "==" and data[field] != value or op == "in" and data[field] not in value:
                return False
            if op == ">" and (data[field] is None or not data[field] > value):
                return False
        return True

    def paths(self) -> tuple[tuple[str, ...], ...]:
        depth = len(self.parts) + 1
        found = tuple(sorted(p for p, data in self.db.docs.items()
                             if len(p) == depth and p[:-1] == self.parts and self.matches(data)))
        return found if self.limit_count is None else found[: self.limit_count]

    async def get(self, transaction: Txn | None = None) -> list[Snap]:
        return self.db._read_query(self, transaction)

    async def stream(self):
        for snap in self.db._read_query(self, None):
            yield snap


class Col(Query):
    def document(self, doc_id: str) -> Ref:
        return Ref(self.db, (*self.parts, doc_id))


class Txn:
    def __init__(self, db: FakeLedgerFirestore):
        self.db = db
        self.reset()

    def reset(self) -> None:
        self.read_docs: dict[tuple[str, ...], tuple[bool, int | None]] = {}
        self.read_queries: list[tuple[Query, tuple]] = []
        self.ops: list[tuple[str, tuple[str, ...], Any]] = []

    def before_read(self) -> None:
        if self.ops:
            raise ReadAfterWrite("a transaction must do all its reads before its writes")

    def create(self, ref: Ref, data: dict) -> None:
        self.ops.append(("create", ref.parts, _copy(data)))

    def update(self, ref: Ref, data: dict) -> None:
        self.ops.append(("update", ref.parts, _copy(data)))

    def set(self, ref: Ref, data: dict, merge: bool = False) -> None:
        self.ops.append(("set_merge" if merge else "set", ref.parts, _copy(data)))

    def delete(self, ref: Ref) -> None:
        self.ops.append(("delete", ref.parts, None))

    def validate(self) -> None:
        """Commit-time check: a document read since changed (or, with ``missing_reads_conflict``, a document read as
        missing now exists), or (with ``phantom_protection``) a query read now returns other documents: Aborted."""
        for parts, (existed, version) in self.read_docs.items():
            if not existed and not self.db.missing_reads_conflict:
                continue
            now = (parts in self.db.docs, self.db.versions.get(parts) if parts in self.db.docs else None)
            if now != (existed, version):
                raise Aborted(f"{'/'.join(parts)} changed since it was read")
        for query, paths in self.read_queries:
            if query.paths() != paths:
                raise Aborted(f"the query on {'/'.join(query.parts)} returns other documents")


class FakeLedgerFirestore:
    def __init__(self, *, phantom_protection: bool = False, missing_reads_conflict: bool = False,
                 max_attempts: int = 5):
        self.docs: dict[tuple[str, ...], dict] = {}
        self.versions: dict[tuple[str, ...], int] = {}
        self.clock = 0
        self.phantom_protection, self.missing_reads_conflict = phantom_protection, missing_reads_conflict
        self.max_attempts = max_attempts
        self.between: Any = None  # between(attempt): runs after an attempt's function, before its commit
        self.commit_errors: dict[int, Exception] = {}  # attempt number (across transactions) -> error at its commit
        self.fail_reads: dict[str, Exception] = {}  # path prefix -> error raised by any read under it
        self.reads = self.writes = self.commits = self.attempts = 0

    # --- the client's surface ---
    def collection(self, name: str) -> Col:
        return Col(self, (name,))

    def document(self, path: str) -> Ref:
        return Ref(self, _key(path))

    def transaction(self) -> Txn:
        return Txn(self)

    # --- test setup and inspection ---
    def put(self, path: str, data: dict) -> None:
        self._apply([("set", _key(path), _copy(data))])

    def get(self, path: str) -> dict | None:
        return _copy(self.docs.get(_key(path)))

    def once(self, hook: Any) -> None:
        """A ``between`` hook that runs at the next commit only (so a writer it runs does not trigger it again)."""
        def run(attempt: int) -> Any:
            self.between = None
            return hook(attempt)
        self.between = run

    # --- reads ---
    def _fail(self, parts: tuple[str, ...]) -> None:
        path = "/".join(parts)
        for prefix, error in self.fail_reads.items():
            if path == prefix or path.startswith(prefix + "/"):
                raise error

    def _read_doc(self, parts: tuple[str, ...], transaction: Txn | None) -> Snap:
        self._fail(parts)
        if transaction is not None:
            transaction.before_read()
            transaction.read_docs.setdefault(parts, (parts in self.docs, self.versions.get(parts)))
        self.reads += 1
        return Snap(self, parts)

    def _read_query(self, query: Query, transaction: Txn | None) -> list[Snap]:
        self._fail(query.parts)
        if transaction is not None:
            transaction.before_read()
        paths = query.paths()
        if transaction is not None:
            for parts in paths:
                transaction.read_docs.setdefault(parts, (True, self.versions[parts]))
            if self.phantom_protection:
                transaction.read_queries.append((query, paths))
        self.reads += max(1, len(paths))
        return [Snap(self, parts) for parts in paths]

    # --- writes: all or nothing ---
    def _apply(self, ops: list) -> None:
        docs, versions, clock = dict(self.docs), dict(self.versions), self.clock
        for kind, parts, data in ops:
            path = "/".join(parts)
            if kind == "create" and parts in docs:
                raise AlreadyExists(f"Document already exists: {path}")
            if kind == "update" and parts not in docs:
                raise NotFound(f"No document to update: {path}")
            clock += 1
            if kind == "delete":
                docs.pop(parts, None)
                versions.pop(parts, None)
                continue
            if kind in ("update", "set_merge"):
                data = {**docs.get(parts, {}), **data}
                data = {k: v for k, v in data.items() if v is not firestore_v1.DELETE_FIELD}
            docs[parts], versions[parts] = data, clock
        self.docs, self.versions, self.clock = docs, versions, clock
        self.writes += len(ops)
        self.commits += 1


def async_transactional(db: FakeLedgerFirestore):
    """Stands in for ``firestore.async_transactional`` on ``db``, as google-cloud-firestore 2.34.1 runs it: each attempt
    runs the function afresh, then commits; ``Aborted`` is retried up to ``db.max_attempts`` times, then raised as the
    SDK's ``ValueError`` chained from it; any other error (from the function or the commit) leaves nothing written and
    is raised unchanged."""

    def decorator(fn: Any) -> Any:
        async def run(transaction: Txn) -> Any:
            last: Exception | None = None
            for _ in range(db.max_attempts):
                attempt = db.attempts
                db.attempts += 1
                transaction.reset()
                result = await fn(transaction)
                if db.between is not None:
                    hook = db.between(attempt)
                    if inspect.isawaitable(hook):
                        await hook
                error = db.commit_errors.pop(attempt, None)
                try:
                    if error is not None:
                        raise error
                    transaction.validate()
                    db._apply(transaction.ops)
                    return result
                except Aborted as exc:
                    last = exc
            raise ValueError(RETRIES_EXHAUSTED.format(db.max_attempts)) from last

        return run

    return decorator

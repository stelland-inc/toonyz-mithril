"""RC4 SA-P4 N2-1a-3b-3b (D-3b3-6, U-4, U-5, C-1 Option A), updated by N2-1a-3c-1 (D-3c-7) and N2-1a-3c-2 (D-3c-6,
U-4 closed): the backend writer closure of the condition ledger, its guard and the episode order.

A static scan of ``app/**/*.py`` (``ast`` only: no application module is imported). Every function that touches the
ledger (``rc3Ledger``), the condition guard (``rc3LedgerGuards``) or the episode order (``series/{s}/episodes``) and
writes to Firestore is either guarded (one ``_run_guarded`` transaction whose callback writes the guard once and does
every write through its own transaction) or the one approved exception, with its reason and its exact callers. Every set below is compared by equality, never as a subset, so a new writer, a lost guard, a new or a
removed caller, or a widened exception fails here.

How it detects (one unit = a top-level function or class method, nested callbacks included; other module or class
statements form ``<module>`` / ``<class X>`` units):
- in scope: ``.collection("rc3Ledger" | "rc3LedgerGuards" | "episodes")``; the names ``_ledger_doc``, ``_episodes_col``,
  ``_condition_guard_ref``, ``_LEDGER_GUARD_COLLECTION``, ``_read_condition_guard``, ``_read_condition_snapshot``; and
  string constants exactly ``"rc3Ledger"`` or ``"rc3LedgerGuards"`` (a docstring that mentions them is not one; a bare
  ``"episodes"`` dictionary key is not either);
- a Firestore write: a call of create, set, update, delete, commit, add, batch, bulk_writer or recursive_delete on a
  document or collection reference (an in-scope helper's result, a ``.collection()``/``.document()`` chain from one,
  a name bound to one, or a streamed snapshot's ``.reference``), on a transaction (a ``transaction``/``txn`` parameter,
  or a ``_run_guarded`` callback's first parameter), on a batch (a name bound to ``.batch()``/``.bulk_writer()``), or
  create/set/update/delete given such a reference first; ``batch``, ``bulk_writer`` and ``recursive_delete`` on
  ``db``; ``add`` only on a collection, never on ``reads`` or a Python set or list.

What it cannot see (honestly: a backend source safeguard, not a proof about every runtime write): names built at
runtime; document references passed in through parameters or attributes (``state.ref`` is caught only on a
``transaction`` or right after a guard read); other Firestore clients; writes to collections outside the three in
scope (a ``series/{s}`` document, for one: hence the reader pin on ``series_owner`` checks call names, not
references); and every writer outside ``app/``: the browser (``EXTERNAL_WRITERS``), the console, scripts.

N2-1a-3c-1 moved the ``ledger`` route to the guarded methods: its ``add`` no longer calls ``add_ledger_proposals``
(which keeps only its proposal use) and ``update_ledger_entry`` is gone (and pinned absent). N2-1a-3c-2 switched
``set_order`` to ``set_episode_order_guarded`` and deleted the legacy order writer, so its temporary exception (U-4)
is gone and its name is pinned absent; the route reads the series' owner through ``series_owner``, pinned to write
nothing. N2-3 (M94) adds one guarded writer, ``answer_state_review_with_ledger``, whose one caller is the owner's
answer route."""

from __future__ import annotations

import ast
import collections
import functools
import pathlib
import textwrap
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
FS = "services/firestore.py"
# Phase 0 P0-5 (SR-3): the series-access check reads the series' owner through the same reader, read-only.
ACCESS = "api/rc3_access.py"
ROUTE = "api/routes/rc3_world.py"
APPROVALS = "api/routes/rc3_approvals.py"  # N2-3: the owner's answer route
CUT = "workers/handlers/rc3_cut_generation.py"

SCOPE_COLLECTIONS = {"rc3Ledger": "ledger", "rc3LedgerGuards": "guard", "episodes": "episodes"}
SCOPE_NAMES = {"_ledger_doc": "ledger", "_episodes_col": "episodes", "_condition_guard_ref": "guard",
               "_LEDGER_GUARD_COLLECTION": "guard", "_read_condition_guard": "guard",
               "_read_condition_snapshot": "guard"}
SCOPE_STRINGS = {"rc3Ledger": "ledger", "rc3LedgerGuards": "guard"}
REF_HELPERS = frozenset({"_ledger_doc", "_episodes_col", "_condition_guard_ref"})
WRITE_METHODS = frozenset({"create", "set", "update", "delete", "commit", "add", "batch", "bulk_writer",
                           "recursive_delete"})
DOCUMENT_WRITES = frozenset({"create", "set", "update", "delete"})
CLIENT_WRITES = frozenset({"batch", "bulk_writer", "recursive_delete"})
TRANSACTION_PARAMS = frozenset({"transaction", "txn"})

# --- the approved classification ------------------------------------------------------------------------------------------

# Guarded writers: kinds touched and Firestore write calls made (exact).
GUARDED = {
    "approve_ledger_heal": ({"ledger", "guard"}, {"update"}),
    "create_ledger_fact": ({"ledger", "guard"}, {"create"}),
    "decide_ledger_entry": ({"ledger", "guard"}, {"update"}),
    "set_episode_order_guarded": ({"episodes", "guard"}, {"set", "delete"}),
    # N2-3 (M94): the owner's answer with its ledger fact: creates the answer and the fact, updates the direction and,
    # for a withdrawal, retires the withdrawn answer's own fact (G2).
    "answer_state_review_with_ledger": ({"ledger", "guard"}, {"create", "update"}),
}


@dataclass(frozen=True)
class ApprovedException:
    """An approved unguarded writer: why, what it may touch and write, and who may call it (each with its reason)."""

    reason: str
    kinds: frozenset
    methods: frozenset
    callers: dict = field(hash=False)


EXCEPTIONS = {
    "add_ledger_proposals": ApprovedException(
        reason=("Proposal persistence (D-3b-1, C-1): the cut worker stores the ledger proposals it generates; an "
                "existing entry is never touched. Since N2-1a-3c-1 no PD-approved fact goes through it."),
        kinds=frozenset({"ledger"}), methods=frozenset({"create"}),
        callers={(CUT, "_keep_end_state"): "permanent: persists the generated ledger proposals of a cut (D-3b-1)"}),
}

# Exact callers (file, unit) of each pinned name, across app/.
CALLERS = {
    **{name: set(exception.callers) for name, exception in EXCEPTIONS.items()},
    # N2-1a-3c-1: the ledger route is the one caller of the guarded ledger methods.
    "create_ledger_fact": {(ROUTE, "ledger")},
    "approve_ledger_heal": {(ROUTE, "ledger")},
    "decide_ledger_entry": {(ROUTE, "ledger")},
    # N2-1a-3c-2: the order route is the one caller of the guarded order writer and of the series-owner reader.
    "set_episode_order_guarded": {(ROUTE, "set_order")},
    # N2-3: the owner's answer route is the one caller of the guarded answer with its ledger fact.
    "answer_state_review_with_ledger": {(APPROVALS, "answer_rc3_state_review")},
    "series_owner": {(ROUTE, "set_order"), (ACCESS, "require_series_access")},
    "_run_guarded": {(FS, name) for name in GUARDED},
    "_write_condition_guard": {(FS, name) for name in GUARDED},
    "_condition_guard_ref": {(FS, "_read_condition_guard")},
    "LedgerGuardState": {(FS, "_read_condition_guard")},
    "_read_condition_guard": {(FS, "_read_condition_snapshot"), (FS, "set_episode_order_guarded")},
}

# Writers outside app/: documentation only; nothing here verifies them.
EXTERNAL_WRITERS = {
    "setRc3LedgerStatus": {
        "location": "src/components/Mithril/services/firestore/rc3Ledger.ts",
        "writes": "a ledger entry's status, from the browser (updateDoc)",
        "note": "outside app/ and not scanned; its security rules and runtime behaviour are not verified here (D-3b-9)",
    },
}


# --- the scanner ----------------------------------------------------------------------------------------------------------


@dataclass
class Unit:
    path: str
    name: str
    nodes: list

    def walk(self) -> Iterator[ast.AST]:
        for node in self.nodes:
            yield from ast.walk(node)

    def calls(self) -> list[ast.Call]:
        return [node for node in self.walk() if isinstance(node, ast.Call)]


@dataclass
class Writer:
    path: str
    name: str
    kinds: set
    methods: set
    calls: list


def units_of(path: str, tree: ast.Module) -> list[Unit]:
    units, loose = [], []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            units.append(Unit(path, node.name, [node]))
        elif isinstance(node, ast.ClassDef):
            body = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    units.append(Unit(path, item.name, [item]))
                else:
                    body.append(item)
            units.append(Unit(path, f"<class {node.name}>", [*node.decorator_list, *node.bases, *body]))
        else:
            loose.append(node)
    units.append(Unit(path, "<module>", loose))
    return units


def called(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return None


def scope_kinds(unit: Unit) -> set[str]:
    kinds = set()
    for node in unit.walk():
        if isinstance(node, ast.Call) and called(node) == "collection" and node.args \
                and isinstance(node.args[0], ast.Constant) and node.args[0].value in SCOPE_COLLECTIONS:
            kinds.add(SCOPE_COLLECTIONS[node.args[0].value])
        elif isinstance(node, ast.Name) and node.id in SCOPE_NAMES:
            kinds.add(SCOPE_NAMES[node.id])
        elif isinstance(node, ast.Attribute) and node.attr in SCOPE_NAMES:
            kinds.add(SCOPE_NAMES[node.attr])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in SCOPE_STRINGS:
            kinds.add(SCOPE_STRINGS[node.value])
    return kinds


def guarded_callbacks(unit: Unit) -> list[ast.AST]:
    """The nested functions ``unit`` passes to ``_run_guarded`` by name."""
    names = {call.args[0].id for call in unit.calls() if called(call) == "_run_guarded" and call.args
             and isinstance(call.args[0], ast.Name)}
    return [node for node in unit.walk() if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names and node not in unit.nodes]


class Bindings:
    """Which names in one unit hold a Firestore reference, a transaction or a batch (assignments followed to a fixed
    point; one unit at a time)."""

    def __init__(self, unit: Unit):
        self.unit = unit
        self.transactions = {arg.arg for node in unit.walk() if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                             for arg in node.args.args if arg.arg in TRANSACTION_PARAMS}
        self.transactions |= {cb.args.args[0].arg for cb in guarded_callbacks(unit) if cb.args.args}
        self.batches: set[str] = set()
        self.refs: set[str] = set()
        self.snapshots: set[str] = set()
        changed = True
        while changed:
            before = (len(self.batches), len(self.refs), len(self.snapshots))
            for node in unit.walk():
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    value = node.value.value if isinstance(node.value, ast.Await) else node.value
                    names = {t.id for t in targets if isinstance(t, ast.Name)}
                    if isinstance(value, ast.Call) and called(value) in ("batch", "bulk_writer"):
                        self.batches |= names
                    elif self.is_ref(value):
                        self.refs |= names
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                    source = node.iter
                    if isinstance(source, ast.Call) and called(source) in ("stream", "get", "list_documents") \
                            and isinstance(source.func, ast.Attribute) and self.is_ref(source.func.value):
                        names = {t.id for t in ast.walk(node.target) if isinstance(t, ast.Name)}
                        (self.refs if called(source) == "list_documents" else self.snapshots).update(names)
            changed = (len(self.batches), len(self.refs), len(self.snapshots)) != before

    def is_ref(self, expr: ast.AST) -> bool:
        if isinstance(expr, ast.Await):
            expr = expr.value
        if isinstance(expr, ast.Name):
            return expr.id in self.refs
        if isinstance(expr, ast.Attribute) and expr.attr == "reference":
            return isinstance(expr.value, ast.Name) and expr.value.id in self.snapshots
        if isinstance(expr, ast.Call):
            name = called(expr)
            if name in REF_HELPERS:
                return True
            if name == "collection" and expr.args and isinstance(expr.args[0], ast.Constant) \
                    and expr.args[0].value in SCOPE_COLLECTIONS:
                return True
            if name in ("collection", "document") and isinstance(expr.func, ast.Attribute):
                return self.is_ref(expr.func.value)
        return False

    def is_write(self, call: ast.Call) -> bool:
        name = called(call)
        if name not in WRITE_METHODS or not isinstance(call.func, ast.Attribute):
            return False
        receiver = call.func.value
        if name == "add":
            return self.is_ref(receiver)  # a collection's add, never reads.add or a set's
        if isinstance(receiver, ast.Name) and receiver.id in self.transactions | self.batches:
            return True
        if self.is_ref(receiver):
            return True
        if name in CLIENT_WRITES and (isinstance(receiver, ast.Name) and receiver.id == "db"
                                      or isinstance(receiver, ast.Attribute) and receiver.attr == "db"):
            return True
        return name in DOCUMENT_WRITES and bool(call.args) and self.is_ref(call.args[0])

    def writes(self) -> list[ast.Call]:
        return [call for call in self.unit.calls() if self.is_write(call)]


def parse(sources: dict[str, str]) -> list[Unit]:
    return [unit for path, text in sorted(sources.items()) for unit in units_of(path, ast.parse(text))]


def writers_in(units: list[Unit]) -> dict[str, Writer]:
    found = {}
    for unit in units:
        kinds = scope_kinds(unit)
        if not kinds:
            continue
        calls = Bindings(unit).writes()
        if calls:
            key = f"{unit.path}:{unit.name}"
            found[key] = Writer(unit.path, unit.name, kinds, {called(c) for c in calls}, calls)
    return found


def callers_in(units: list[Unit], name: str) -> set[tuple[str, str]]:
    return {(unit.path, unit.name) for unit in units for call in unit.calls() if called(call) == name}


def identifier_sites(units: list[Unit], identifier: str) -> collections.Counter:
    """Every exact occurrence of ``identifier``: a definition, a name, an attribute, a string constant (getattr), an
    import or a keyword."""
    sites: collections.Counter = collections.Counter()
    for unit in units:
        for node in unit.walk():
            kind = None
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == identifier:
                kind = "def"
            elif isinstance(node, ast.Name) and node.id == identifier:
                kind = "name"
            elif isinstance(node, ast.Attribute) and node.attr == identifier:
                kind = "attribute"
            elif isinstance(node, ast.Constant) and node.value == identifier:
                kind = "string"
            elif isinstance(node, ast.alias) and identifier in (node.name, node.asname):
                kind = "import"
            elif isinstance(node, (ast.keyword, ast.arg)) and getattr(node, "arg", None) == identifier:
                kind = "keyword"
            if kind:
                sites[(unit.path, unit.name, kind)] += 1
    return sites


def guarded_problem(unit: Unit) -> str | None:
    """Why ``unit`` is not a guarded writer, or None: one ``_run_guarded`` call given a nested callback; that callback
    writes the guard exactly once with its own transaction; and every Firestore write of the unit is inside it, made
    on that transaction."""
    runs = [call for call in unit.calls() if called(call) == "_run_guarded"]
    if len(runs) != 1:
        return "calls _run_guarded once"
    callbacks = guarded_callbacks(unit)
    if len(callbacks) != 1 or len(runs[0].args) != 1:
        return "gives _run_guarded one nested callback"
    callback = callbacks[0]
    if not callback.args.args:
        return "the callback takes the transaction"
    transaction = callback.args.args[0].arg
    inside = {id(node) for node in ast.walk(callback)}
    guards = [call for call in unit.calls() if called(call) == "_write_condition_guard"]
    if len(guards) != 1 or id(guards[0]) not in inside:
        return "writes the guard once, inside the callback"
    first = guards[0].args[0] if guards[0].args else None
    if not (isinstance(first, ast.Name) and first.id == transaction):
        return "gives the guard write the callback's transaction"
    for call in Bindings(unit).writes():
        receiver = call.func.value
        if id(call) not in inside or not (isinstance(receiver, ast.Name) and receiver.id == transaction):
            return f"writes only through the callback's transaction (line {call.lineno}: .{called(call)})"
    return None


@functools.cache
def app_sources() -> dict[str, str]:
    return {path.relative_to(APP).as_posix(): path.read_text(encoding="utf-8") for path in sorted(APP.rglob("*.py"))
            if "__pycache__" not in path.parts}


@functools.cache
def app_units() -> tuple[Unit, ...]:
    return tuple(parse(app_sources()))


def unit(path: str, name: str) -> Unit:
    found = [u for u in app_units() if (u.path, u.name) == (path, name)]
    assert len(found) == 1, f"{path}:{name} is not one unit"
    return found[0]


# --- the backend's closure ---------------------------------------------------------------------------------------------


def test_the_scan_reads_the_whole_backend():
    sources = app_sources()
    assert len(sources) > 100 and FS in sources and ROUTE in sources and CUT in sources
    assert any(u.name == "set_episode_order_guarded" for u in app_units())


def test_every_writer_is_guarded_or_an_approved_exception():
    found = writers_in(list(app_units()))
    assert set(found) == {f"{FS}:{name}" for name in (*GUARDED, *EXCEPTIONS)}


def test_the_exceptions_are_exactly_the_approved_one_with_its_reasons():
    # N2-1a-3c-2: the temporary U-4 exception for the legacy order writer is gone with it.
    assert set(EXCEPTIONS) == {"add_ledger_proposals"}
    assert not set(EXCEPTIONS) & set(GUARDED)
    for exception in EXCEPTIONS.values():
        assert exception.reason.strip() and exception.callers
        assert all(isinstance(why, str) and why.strip() for why in exception.callers.values())
    assert set(EXCEPTIONS["add_ledger_proposals"].callers) == {(CUT, "_keep_end_state")}  # proposals only (C-1)


@pytest.mark.parametrize("name", sorted(GUARDED))
def test_a_guarded_writer_keeps_its_guard(name):
    assert guarded_problem(unit(FS, name)) is None
    writer = writers_in([unit(FS, name)])[f"{FS}:{name}"]
    assert (writer.kinds, writer.methods) == GUARDED[name]


@pytest.mark.parametrize("name", sorted(EXCEPTIONS))
def test_an_exception_writes_only_what_it_was_approved_for(name):
    writer = writers_in([unit(FS, name)])[f"{FS}:{name}"]
    exception = EXCEPTIONS[name]
    assert writer.kinds == set(exception.kinds) and writer.methods == set(exception.methods)
    assert not any(called(call) == "_write_condition_guard" for call in unit(FS, name).calls())


def test_every_episode_order_writer_is_guarded():
    found = writers_in(list(app_units()))
    assert {w.name for w in found.values() if "episodes" in w.kinds} == {"set_episode_order_guarded"}
    assert {w.name for w in found.values() if "guard" in w.kinds} == set(GUARDED)  # only guarded writers near the guard


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_the_callers_are_exactly_the_approved_ones(name):
    assert callers_in(list(app_units()), name) == CALLERS[name]


def test_the_legacy_order_writer_is_gone_for_good():
    # N2-1a-3c-2 (U-4): no definition, call, alias, getattr string or import of it anywhere in app/.
    assert identifier_sites(list(app_units()), "set_episode_order") == collections.Counter()


def test_the_guarded_order_writer_has_its_one_route_call():
    assert identifier_sites(list(app_units()), "set_episode_order_guarded") == collections.Counter({
        (FS, "set_episode_order_guarded", "def"): 1, (ROUTE, "set_order", "attribute"): 1})


def test_the_series_owner_reader_writes_nothing():
    # D-3c-6, T-5. The writer scan follows references into the three collections in scope only, so a write to the
    # series document would pass it unseen: no call of the reader may carry a write method's name at all.
    reader = unit(FS, "series_owner")
    assert not {called(call) for call in reader.calls()} & WRITE_METHODS
    assert not Bindings(reader).writes()
    assert f"{FS}:series_owner" not in writers_in(list(app_units()))
    assert identifier_sites(list(app_units()), "series_owner") == collections.Counter({
        (FS, "series_owner", "def"): 1, (ROUTE, "set_order", "attribute"): 1,
        (ACCESS, "require_series_access", "attribute"): 1})


def test_the_legacy_ledger_writer_is_gone_for_good():
    # N2-1a-3c-1 (D-3c-7): no definition, call, alias, getattr string or import of it anywhere in app/.
    assert identifier_sites(list(app_units()), "update_ledger_entry") == collections.Counter()


def test_the_guard_infrastructure_is_no_writer_of_its_own():
    helper = unit(FS, "_write_condition_guard")
    parameter = helper.nodes[0].args.args[0].arg
    writes = Bindings(helper).writes()
    assert parameter == "transaction" and {called(c) for c in writes} == {"update", "create"}
    assert all(isinstance(c.func.value, ast.Name) and c.func.value.id == parameter for c in writes)
    for name in ("_condition_guard_ref", "_read_condition_guard", "_run_guarded", "_read_condition_snapshot"):
        assert not Bindings(unit(FS, name)).writes(), name
    for name in GUARDED:  # its one call sits inside each guarded writer's callback (test_a_guarded_writer_keeps...)
        assert sum(called(c) == "_write_condition_guard" for c in unit(FS, name).calls()) == 1


def test_the_collection_names_live_only_in_their_helpers():
    units = list(app_units())
    collections_at = collections.defaultdict(set)
    strings_at = collections.defaultdict(set)
    for u in units:
        for node in u.walk():
            if isinstance(node, ast.Call) and called(node) == "collection" and node.args \
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value in SCOPE_COLLECTIONS:
                collections_at[node.args[0].value].add((u.path, u.name))
            if isinstance(node, ast.Constant) and node.value in SCOPE_STRINGS:
                strings_at[node.value].add((u.path, u.name))
    ledger = {(FS, "add_ledger_proposals"), (FS, "list_ledger"), (FS, "_ledger_doc"), (FS, "_condition_entries_in")}
    assert dict(collections_at) == {"rc3Ledger": ledger, "episodes": {(FS, "_episodes_col")}}
    assert dict(strings_at) == {"rc3Ledger": ledger, "rc3LedgerGuards": {(FS, "<module>")}}
    assert {(u.path, u.name) for u in units for n in u.walk()
            if isinstance(n, ast.Name) and n.id == "_LEDGER_GUARD_COLLECTION"} == {(FS, "<module>"),
                                                                                (FS, "_condition_guard_ref")}


def test_the_browser_writer_is_documented_not_verified():
    assert set(EXTERNAL_WRITERS) == {"setRc3LedgerStatus"}
    entry = EXTERNAL_WRITERS["setRc3LedgerStatus"]
    assert entry["location"].startswith("src/") and "not verified" in entry["note"]


# --- the scanner on small sources (it detects, and it does not over-detect) ------------------------------------------------


def scan(source: str) -> dict[str, Writer]:
    return writers_in(parse({"x.py": textwrap.dedent(source)}))


@pytest.mark.parametrize(("source", "kinds", "methods"), [
    ("""
     class S:
         async def w(self, p, e):
             await self._ledger_doc(p, e).set({})
     """, {"ledger"}, {"set"}),
    ("""
     class S:
         def w(self, s, p):
             batch = self.db.batch()
             batch.delete(self._episodes_col(s).document(p))
             batch.commit()
     """, {"episodes"}, {"batch", "delete", "commit"}),
    ("""
     def w(db):
         db.collection("projects").document("p").collection("rc3Ledger").add({"value": "x"})
     """, {"ledger"}, {"add"}),
    ("""
     class S:
         def w(self, tx, p):
             tx.update(self._condition_guard_ref(p, None), {"revision": 2})
     """, {"guard"}, {"update"}),
    ("""
     class S:
         async def w(self, transaction, p):
             state = await self._read_condition_guard(transaction, p, None)
             transaction.update(state.ref, {"revision": 9})
     """, {"guard"}, {"update"}),
    ("""
     class S:
         async def w(self, p, e):
             ref = self._ledger_doc(p, e)
             alias = ref
             await alias.delete()
     """, {"ledger"}, {"delete"}),
    ("""
     class S:
         async def w(self, s):
             async for doc in self._episodes_col(s).stream():
                 await doc.reference.delete()
     """, {"episodes"}, {"delete"}),
    ("""
     class S:
         async def w(self, s):
             col = self.db.collection("series").document(s).collection("episodes")
             await col.document("x").set({"order": 1})
     """, {"episodes"}, {"set"}),
])
def test_the_scanner_finds_a_writer(source, kinds, methods):
    found = scan(source)
    assert len(found) == 1
    writer = next(iter(found.values()))
    assert (writer.kinds, writer.methods) == (kinds, methods)


@pytest.mark.parametrize("source", [
    """
    class S:
        async def r(self, s):
            reads = Reads()
            docs = await self._episodes_col(s).get()
            reads.add(len(docs))
    """,
    """
    def r(fields):
        fields.update({"episodes": 3})
    """,
    """
    class S:
        def r(self):
            '''Lives at series/{s}/rc3LedgerGuards/conditions.'''
            self.cache.update({})
    """,
    """
    class S:
        async def r(self, p, e):
            ref = self._ledger_doc(p, e)
            entry = (await ref.get()).to_dict()
            entry.update({"value": "x"})
            seen = set()
            seen.add(entry["value"])
    """,
    """
    class S:
        async def r(self, project_id):
            await self.db.collection("projects").document(project_id).update({"name": "x"})
    """,
])
def test_the_scanner_ignores_what_is_no_ledger_write(source):
    assert scan(source) == {}


@pytest.mark.parametrize(("source", "count"), [
    ("def f(runs):\n    return getattr(runs, 'set_episode_order')\n", 1),
    ("def f(runs):\n    call = runs.set_episode_order\n    return call\n", 1),
    ("from app.services.firestore import set_episode_order\n", 1),
    ("def f(runs):\n    return runs.set_episode_order_guarded('s', ['p'], {}, 'p')\n", 0),
    ("def f():\n    '''Calls set_episode_order later.'''\n", 0),
])
def test_the_identifier_pin_sees_aliases_and_getattr_but_not_the_guarded_name(source, count):
    assert sum(identifier_sites(parse({"x.py": source}), "set_episode_order").values()) == count


GUARDED_SOURCE = """
class S:
    async def g(self, p):
        async def fn(transaction, attempt):
            guard = await self._read_condition_guard(transaction, p, None)
            transaction.set(self._ledger_doc(p, "e"), {})
            self._write_condition_guard(transaction, guard, attempt, op="fact_create", project_id=p, entry_id="e",
                                        actor_uid="u")
        return await self._run_guarded(fn)
"""
GUARD_LINE = ('            self._write_condition_guard(transaction, guard, attempt, op="fact_create", project_id=p, '
              'entry_id="e",\n                                        actor_uid="u")\n')


def test_the_guarded_shape_is_recognised():
    (g,) = [u for u in parse({"x.py": GUARDED_SOURCE}) if u.name == "g"]
    assert guarded_problem(g) is None


@pytest.mark.parametrize(("old", "new"), [
    (GUARD_LINE, ""),  # no guard write
    (GUARD_LINE, GUARD_LINE + GUARD_LINE),  # two
    (GUARD_LINE, "            pass\n"),
    ('            transaction.set(self._ledger_doc(p, "e"), {})\n',
     '            await self._ledger_doc(p, "e").set({})\n'),  # a write beside the transaction
    ("        return await self._run_guarded(fn)\n",
     "        await self._run_guarded(fn)\n        await self._ledger_doc(p, 'x').delete()\n"),  # after it
    ("        return await self._run_guarded(fn)\n",
     "        await self._run_guarded(fn)\n        return await self._run_guarded(fn)\n"),  # twice
    ("        return await self._run_guarded(fn)\n", "        return await self._run_guarded(self.other)\n"),
    ("self._write_condition_guard(transaction, guard,", "self._write_condition_guard(other, guard,"),
    ("        return await self._run_guarded(fn)\n",
     "        self._write_condition_guard(None, None, None, op='x', project_id=p, entry_id=None, actor_uid='u')\n"
     "        return await self._run_guarded(fn)\n"),  # a guard write outside the callback
])
def test_a_broken_guarded_shape_is_caught(old, new):
    assert GUARDED_SOURCE.count(old) == 1
    (g,) = [u for u in parse({"x.py": GUARDED_SOURCE.replace(old, new)}) if u.name == "g"]
    assert guarded_problem(g) is not None

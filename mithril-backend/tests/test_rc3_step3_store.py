"""Step 3 M1-6 (S3-101), phase 2, step 2.1: the store's pieces that need no Firestore. A request's intake, what the
planner is given, the server's time, the checks of a plan's writes and of Firestore's rules for values, the staging of the
writes, and what each error means. Records live in memory here (the planner tests' ``Db``); the emulator comes in step 2.2.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import functools
import gc
import inspect
import json
import math
import re
import threading
import time
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import grpc
import pytest
from google.api_core import exceptions as gexc

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_scope as SC
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store_plan import (
    CHOOSE,
    KEY,
    MACHINES,
    MODEL,
    OTHER,
    OWNER,
    OWNER_ID,
    PROJECT,
    READ,
    SCRIPT,
    SERIES,
    TEXTS,
    Db,
    Grown,
    add_state,
    approved,
    conflicted,
    design,
    filled_to,
    long_history,
    made,
    op,
    person,
    spread,
    state,
    suggest,
)

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"
APP = SERVICES.parent
NOW = datetime(2026, 11, 26, 9, 30, 15, 123456, tzinfo=timezone.utc)


def raw(request):
    return json.dumps(request, ensure_ascii=False).encode("utf-8")


def through_the_store(db, request, by=OWNER, now=NOW):
    """A request as the store plans it: received as bytes, planned on what is stored, its repeat looked up by its ID."""
    asked = S.intake(raw(request))
    repeat = db.docs.get(P.request_path(db.root, asked["recordKey"], asked["requestId"]))
    return S.plan_request(asked, root=db.root, by=by, at=S.server_time(lambda: now), stored=db.read(asked["recordKey"]),
                          repeat=repeat)


def code_of(call, *args, **kwargs):
    with pytest.raises((P.PlanError, S.StoreDefect)) as caught:
        call(*args, **kwargs)
    return caught.value.code


# --- a request's intake -------------------------------------------------------------------------------------------


def test_every_kind_of_request_is_taken_and_nothing_else_is():
    """Phase 5 (A-08): create, change, approve, discard and confirm. (Phase 2 took create and change only.)"""
    db = approved()
    confirm = {"requestId": "request_999999", "kind": "confirm", "recordKey": KEY, "reason": "r", "version": 1, "confirmations": 0}
    for request in (db.ask("create", content=person("chr_2")), db.ask("change", ops=[design("shared.build", "큰 키")]),
                    db.ask("approve"), db.ask("discard"), confirm):
        assert S.intake(raw(request))["kind"] == request["kind"]
    assert S.PHASE_KINDS == ("create", "change", "approve", "discard", "confirm")
    # what reaches plan_request without the intake is held to the same
    for request in ({"kind": "erase"}, {}):
        assert code_of(S.plan_request, request, root=db.root, by=OWNER, at=S.server_time(), stored=db.read(),
                       repeat=None) == "NOT_IN_PHASE"


def test_a_request_is_read_by_the_planner_as_it_was_received():
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    assert code_of(S.intake, json.dumps(request)) == "REQUEST"  # text, not bytes
    assert code_of(S.intake, b"{") == "REQUEST"
    assert code_of(S.intake, b'{"kind": "change", "kind": "change"}') == "REQUEST"  # a field given twice
    assert code_of(S.intake, raw(request)[:-1] + b', "x": NaN}') == "REQUEST"
    for claim in ({"by": OWNER}, {"owner_id": OWNER_ID}, {"at": "2026-01-01T00:00:00Z"}, {"root": SERIES}, {"links": []},
                  {"texts": TEXTS}, {"episode": "ep1"}):
        assert code_of(S.intake, raw({**request, **claim})) == "REQUEST", claim  # a request says none of them
    big = raw({**request, "reason": "가" * 90_000})
    assert len(big) > P.LIMITS.request and code_of(S.intake, big) == "REQUEST_SIZE"  # the bytes as they arrived


# --- what the planner is given ----------------------------------------------------------------------------------


def test_the_planner_is_given_no_owner_no_link_no_text_and_no_episode(monkeypatch):
    """Without a decider (phase 5's ``Decider``, made only by ``decider_of`` from the server's word) the planner is given
    no owner and no marks; no text unless its caller hands the story's (a quote
    is checked against it, owner decision 2026-12-19); an episode only for a confirmation; the links only as the store read
    them (phase 3: the project's link to the record, none here)."""
    assert list(inspect.signature(S.planner_inputs).parameters) == ["root", "by", "at", "stored", "repeat", "decider", "kind",
                                                                    "links", "texts"]
    assert list(inspect.signature(S.plan_request).parameters) == ["request", "root", "by", "at", "stored", "repeat",
                                                                  "decider", "links", "texts"]
    db = approved()
    seen = []
    real = P.plan
    monkeypatch.setattr(P, "plan", lambda request, **given: seen.append(given) or real(request, **given))
    through_the_store(db, db.ask("change", ops=[design("shared.build", "큰 키")]))
    (given,) = seen
    assert {k: given[k] for k in ("owner_id", "links", "texts", "episode_root", "episode", "marks")} == {
        "owner_id": None, "links": [], "texts": None, "episode_root": None, "episode": None, "marks": None}
    assert given["limits"] is P.LIMITS and given["root"] == db.root and given["by"] == OWNER and facts.is_time(given["at"])


def test_the_servers_time_is_the_one_form_m1_1_takes():
    assert S.server_time(lambda: NOW) == "2026-11-26T09:30:15.123456+00:00"
    assert S.server_time(lambda: NOW.replace(microsecond=0)) == "2026-11-26T09:30:15.000000+00:00"
    seoul = NOW.astimezone(timezone(timedelta(hours=9)))
    assert S.server_time(lambda: seoul) == "2026-11-26T09:30:15.123456+00:00"  # always UTC
    assert len(S.server_time()) == len(P._LONGEST_AT) and facts.is_time(S.server_time())
    for bad in (lambda: NOW.replace(tzinfo=None), lambda: "2026-11-26", lambda: None):
        with pytest.raises(ValueError):
            S.server_time(bad)


def test_a_record_is_created_and_changed_through_the_store_by_people_and_machines():
    db = Db()
    content = person()
    planned = through_the_store(db, db.ask("create", content=content), by=SCRIPT)
    assert planned["outcome"] == "write" and planned["answer"]["decisions"] == 1
    db.commit(planned)
    for n, (by, ops) in enumerate(((MODEL, [suggest("shared.skin", "흰")]), (OWNER, [design("shared.build", "큰 키")]),
                                   (OTHER, [suggest("shared.outfit", "교복")]), (READ, [suggest("shared.face", "둥근")])), 1):
        planned = through_the_store(db, db.ask("change", ops=ops), by=by, now=NOW + timedelta(seconds=n))
        assert planned["outcome"] == "write"
        db.commit(planned)
    history = db.history()
    assert history["head"]["decisions"] == 5 and P.versions.history_errors(history) == []
    stored = db.docs[P.decision_path(PROJECT, KEY, 5)]["doc"]
    assert stored["by"] == READ and stored["at"] == "2026-11-26T09:30:19.123456+00:00"


def test_a_request_done_before_gets_its_answer_and_another_under_its_id_is_refused():
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    planned = db.commit(through_the_store(db, request))
    again = through_the_store(db, request)
    assert again == {"outcome": "repeat", "answer": planned["answer"]}
    assert S.result_of_plan(again, 1) == S.StoreResult("repeat", answer=planned["answer"], attempts=1)
    for other, by in (({**request, "reason": "다른 이유"}, OWNER), (request, OTHER), (request, MODEL)):
        assert code_of(through_the_store, db, other, by=by) == "REQUEST_MISMATCH"
    stale = db.ask("change", ops=[design("shared.skin", "흰")], decisions=1)
    assert code_of(through_the_store, db, stale) == "STALE"


def test_no_quote_is_taken_without_the_episodes_text():
    db = approved()
    for by in (MODEL, OWNER):
        err = pytest.raises(P.PlanError, through_the_store, db, db.ask("change", ops=[state("shared.eyes", "갈색", "갈색 머리")]), by=by)
        assert err.value.code == "TEXT_UNKNOWN"
    content = person("chr_2")
    content["shared"]["eyes"] = facts.suggested({"ko": "갈색"}, by=SCRIPT, at="2026-11-26T09:30:15.123456+00:00")
    assert through_the_store(db, db.ask("create", "chr_2", content=content), by=SCRIPT)["outcome"] == "write"  # no quote in it


def test_decision_a_is_not_reached_through_the_store_while_no_owner_is_trusted():
    """With its owner, the planner settles beyond the 1,000 entries (decision A, unchanged). Through the store, which gives
    it no owner, the same settle is a change like any other and meets the line."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL).rename(996)
    db = Db(root=SERIES).put(grown.history)
    assert len(grown.decisions) == 1000
    request = db.ask("change", ops=CHOOSE)
    with_owner = db.plan(request)
    assert [(n["code"], n["rule"]) for n in with_owner["notes"] if n["code"] == "SETTLED_BEYOND"] == [("SETTLED_BEYOND", "ENTRIES")]
    err = pytest.raises(P.PlanError, through_the_store, db, request).value
    assert (err.code, err.detail) == ("ENTRIES", {"limit": 1000, "value": 1001})
    small = conflicted()  # within the lines a settle is an ordinary change, written with no note
    planned = through_the_store(small, small.ask("change", ops=CHOOSE))
    assert planned["outcome"] == "write" and not [n for n in planned["notes"] if n["code"] == "SETTLED_BEYOND"]


def test_decision_c_lines_reach_the_planner_through_the_store():
    db = Db(root=SERIES).put(Grown().approve().rename(897).history)
    assert db.history()["head"]["decisions"] == 899
    db.commit(through_the_store(db, db.ask("change", ops=[suggest("shared.build", "큰 키")]), by=SCRIPT))  # the 900th
    for by in MACHINES:
        err = pytest.raises(P.PlanError, through_the_store, db, db.ask("change", ops=[suggest("shared.skin", "흰")]), by=by).value
        assert (err.code, err.detail) == ("ENTRIES", {"limit": 900, "value": 901})
    for by in (OWNER, OTHER, "owner:someone_else"):  # any owner: writer is a person (decision C; the approver is open)
        assert through_the_store(db, db.ask("change", ops=[design("shared.skin", "흰")]), by=by)["outcome"] == "write"


# --- what a plan may write ----------------------------------------------------------------------------------------


def planned_change(by=OWNER):
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    return db, request, through_the_store(db, request, by=by)


def test_every_plan_meets_the_checks_of_its_writes():
    for db in (Db(), approved(), made(root=SERIES)):
        request = db.ask("create", content=person()) if db.history() is None else db.ask("change", ops=[suggest("shared.skin", "흰")])
        planned = through_the_store(db, request, by=MODEL)
        assert S.write_errors(planned["writes"], root=db.root, key=KEY, request_id=request["requestId"]) == []
        for w in planned["writes"]:
            assert S.firestore_value_errors(w["data"]) == []


def test_a_write_that_is_not_one_decision_of_this_record_is_refused():
    db, request, planned = planned_change()
    writes = planned["writes"]
    head = P.record_path(db.root, KEY)
    check = lambda ws: S.write_errors(ws, root=db.root, key=KEY, request_id=request["requestId"])  # noqa: E731
    decision = next(w for w in writes if "/decisions/" in w["path"])
    asked = next(w for w in writes if "/requests/" in w["path"])
    changed = {
        "elsewhere": [*writes, {"op": "set", "path": "projects/p1/chapter/data", "data": P.wrap({})}],
        "a link": [*writes, {"op": "set", "path": f"projects/p1/rc3Links/{KEY}", "data": P.wrap({})}],
        "another record": [*writes, {"op": "set", "path": P.record_path(db.root, "chr_2"), "data": P.wrap({})}],
        "another root": [{**w, "path": w["path"].replace(PROJECT, "projects/p2")} for w in writes],
        "a version beyond its form": [*writes, {"op": "create", "path": f"{head}/versions/1", "data": P.wrap({})}],
        "another collection": [*writes, {"op": "create", "path": f"{head}/notes/000001", "data": P.wrap({})}],
        "written twice": [*writes, copy.deepcopy(writes[0])],
        "an update": [{**writes[0], "op": "update"}, *writes[1:]],
        "a delete": [*writes, {"op": "delete", "path": f"{head}/versions/000001", "data": P.wrap({})}],
        "an entry written over": [{**w, "op": "set"} if w is decision else w for w in writes],
        "a request written over": [{**w, "op": "set"} if w is asked else w for w in writes],
        "no request record": [w for w in writes if w is not asked],
        "another request's record": [{**w, "path": P.request_path(db.root, KEY, "request_other")} if w is asked else w for w in writes],
        "two requests": [*writes, {**asked, "path": P.request_path(db.root, KEY, "request_two_")}],
        "no entry": [w for w in writes if w is not decision],
        "two entries": [*writes, {**decision, "path": P.decision_path(db.root, KEY, 99)}],
        "no head": [w for w in writes if w["path"] != head],
        "not the store's form": [{**writes[0], "data": writes[0]["data"]["doc"]}, *writes[1:]],
        "one more field": [{**writes[0], "data": {**writes[0]["data"], "updatedAt": 1}}, *writes[1:]],
        "a write with more": [{**writes[0], "merge": True}, *writes[1:]],
        "a nested array": [{**writes[0], "data": P.wrap({"x": [[1]]})}, *writes[1:]],
        "nothing": [],
        "no list": {"writes": writes},
    }
    for name, ws in changed.items():
        assert check(ws), name
        assert code_of(S.require_writes, ws, root=db.root, key=KEY, request_id=request["requestId"]) == "STORE_WRITES", name
    assert check(writes) == []


def test_a_plan_with_a_wrong_write_is_never_handed_on(monkeypatch):
    db, request, _ = planned_change()
    real = P.plan

    def wrong(request, **given):
        planned = real(request, **given)
        planned["writes"].append({"op": "set", "path": "projects/p1/chapter/data", "data": P.wrap({})})
        return planned

    monkeypatch.setattr(P, "plan", wrong)
    err = pytest.raises(S.StoreDefect, through_the_store, db, db.ask("change", ops=[design("shared.skin", "흰")])).value
    assert err.code == "STORE_WRITES" and S.classify(err) == "defect"
    result = S.result_of_refusal(err, 1)
    assert (result.outcome, result.code, result.defect) == ("refused", "STORE_WRITES", True)
    monkeypatch.setattr(P, "plan", lambda request, **given: {"outcome": "maybe"})
    assert code_of(through_the_store, db, db.ask("change", ops=[design("shared.skin", "흰")])) == "STORE_WRITES"


def test_firestores_rules_for_values():
    fine = {"doc": {"a": [1, "x", None, True, 1.5, {"b": [2]}], "n": 2**63 - 1, "m": -(2**63), "가": "한글"}, "meta": {"rules": 1}}
    assert S.firestore_value_errors(fine) == []
    bad = {
        "an array in an array": {"doc": {"a": [[1]]}},
        "an array in an array, deeper": {"doc": {"a": [{"b": [1, [2]]}]}},
        "beyond 64 bits": {"doc": {"n": 2**63}},
        "below 64 bits": {"doc": {"n": -(2**63) - 1}},
        "not a number": {"doc": {"n": math.nan}},
        "infinite": {"doc": {"n": math.inf}},
        "bytes": {"doc": {"b": b"x"}},
        "a time": {"doc": {"t": NOW}},
        "a set": {"doc": {"s": {1}}},
        "a tuple": {"doc": {"t": (1,)}},
        "a lone surrogate": {"doc": {"s": "\ud800"}},
        "an empty name": {"doc": {"": 1}},
        "a name that is no word": {"doc": {1: 1}},
        "a reserved name": {"doc": {"__name__": 1}},
        "a reserved name, deeper": {"doc": {"a": {"__x__": 1}}},
        "a reserved name, at the top": {"__doc__": {}},
        "a name too long": {"doc": {"x" * 1501: 1}},
        "a name with a surrogate": {"doc": {"\udc00": 1}},
    }
    for name, data in bad.items():
        assert S.firestore_value_errors(data), name
    assert S.firestore_value_errors({"doc": {"x" * 1500: 1, "_a_": 1, "__": 1, "a__b__": 1}}) == []
    assert S.firestore_value_errors("x") == ["a document is a map"]


def test_maps_and_arrays_are_twenty_deep_at_most():
    def deep(n):
        value = 1
        for _ in range(n):
            value = {"k": value}
        return value

    assert S.firestore_value_errors({"doc": deep(19)}) == []  # the field doc.k…k is the 20th level
    assert S.firestore_value_errors({"doc": deep(20)}) == ["doc" + ".k" * 20 + ": nested deeper than 20"]
    in_arrays = {"doc": {"a": [{"b": [{"c": 1}]}]}}  # doc, a, a[0], b, b[0], c: 6 levels
    assert S.firestore_value_errors(in_arrays) == []
    value = 1
    for i in range(20):
        value = [value] if i % 2 else {"k": value}
    assert S.firestore_value_errors({"doc": value}) and not S.firestore_value_errors({"doc": value["k"] if isinstance(value, dict)
                                                                                     else value[0]})


def test_many_errors_are_cut_short():
    assert len(S.firestore_value_errors({"doc": {f"k{i}": [[1]] for i in range(50)}})) == 20


# --- the staging of writes ----------------------------------------------------------------------------------------


class Spy:
    """A transaction and a client that only record. Anything but a create or a set fails."""

    def __init__(self):
        self.calls = []

    def document(self, path):
        self.calls.append(("document", path))
        return ("ref", path)

    def create(self, ref, data):
        self.calls.append(("create", ref, data))

    def set(self, ref, data, **options):
        self.calls.append(("set", ref, data, options))

    def __getattr__(self, name):
        raise AssertionError(f"the store called {name}")


def test_the_staged_writes_are_the_plan_in_its_order_and_nothing_else():
    _, _, planned = planned_change()
    spy = Spy()
    S.stage_writes(spy, spy.document, planned["writes"])
    expected = []
    for w in planned["writes"]:
        expected.append(("document", w["path"]))
        expected.append(("create", ("ref", w["path"]), w["data"]) if w["op"] == "create" else ("set", ("ref", w["path"]), w["data"], {}))
    assert spy.calls == expected
    assert all(call[2] is w["data"] for call, w in zip([c for c in spy.calls if c[0] != "document"], planned["writes"], strict=True))
    for wrong in ([{**planned["writes"][0], "op": "update"}, *planned["writes"]], [*planned["writes"], {"op": "delete", "path": "x"}],
                  [*planned["writes"], "x"], "x"):
        spy = Spy()
        assert code_of(S.stage_writes, spy, spy.document, wrong) == "STORE_WRITES" and spy.calls == []  # looked at before staging


# --- what an error means ------------------------------------------------------------------------------------------


class _Rpc(grpc.RpcError):
    pass


def chained(error, cause=None, context=None):
    error.__cause__, error.__context__ = cause, context
    return error


def test_each_error_means_what_the_table_says():
    exhausted = chained(ValueError(f"{S._RETRIES_EXHAUSTED}1 attempts. Reason: aborted"), cause=gexc.Aborted("x"))
    table = {
        "refuse": [P.PlanError("STALE", "x"), P.PlanError("NOT_IN_PHASE", "x")],
        "defect": [S.StoreDefect("STORE_SHAPE", "x"), gexc.InvalidArgument("too big")],
        "retry": [gexc.Aborted("x"), gexc.AlreadyExists("x"), gexc.DeadlineExceeded("x"), gexc.ServiceUnavailable("x"), exhausted],
        "configuration": [gexc.PermissionDenied("x"), gexc.Unauthenticated("x")],
        "raise": [ValueError("x"), chained(ValueError("x"), cause=gexc.Aborted("x")), chained(ValueError(S._RETRIES_EXHAUSTED),
                  cause=RuntimeError()), RuntimeError("x"), KeyError("x"), gexc.NotFound("x"), gexc.Conflict("x")],
    }
    for meaning, errors in table.items():
        for error in errors:
            assert S.classify(error) == meaning, (meaning, error)


def test_the_error_that_ended_a_transaction_is_the_earliest_one():
    """When the rollback fails too, the SDK raises the rollback's error with the first as its context."""
    first = gexc.Aborted("the commit collided")
    rollback = chained(gexc.ServiceUnavailable("rollback failed"), context=chained(first, context=_Rpc()))
    assert S.transaction_error(rollback) is first and S.classify(rollback) == "retry"
    refused = chained(gexc.InternalServerError("rollback failed"), context=P.PlanError("STALE", "x"))
    assert S.classify(refused) == "refuse"
    alone = gexc.Aborted("x")
    assert S.transaction_error(alone) is alone
    only_grpc = chained(gexc.Aborted("x"), context=_Rpc())
    assert S.transaction_error(only_grpc) is only_grpc


def test_results():
    err = P.PlanError("ENTRIES", "too long", limit=900, value=901)
    err.notes = [{"code": "WORK_NOTE", "limit": 15_000, "value": 15_001}]
    assert S.result_of_refusal(err, 2) == S.StoreResult("refused", code="ENTRIES", detail={"limit": 900, "value": 901},
                                                         notes=err.notes, attempts=2)
    planned = {"outcome": "write", "writes": [], "answer": {"recordKey": KEY}, "notes": err.notes}
    assert S.result_of_plan(planned, 1) == S.StoreResult("written", answer={"recordKey": KEY}, notes=err.notes, attempts=1)
    with pytest.raises(KeyError):
        S.result_of_plan({"outcome": "maybe", "answer": {}}, 1)
    with pytest.raises(AttributeError):
        S.result_of_plan(planned, 1).outcome = "refused"


# --- what the store is made of, and who uses it -----------------------------------------------------------------


def test_the_store_imports_little_builds_no_client_and_nothing_uses_it():
    source = (SERVICES / "rc3_step3_store.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" if node.module == "app.core" else node.module for alias in node.names}
    assert imported == {"__future__", "asyncio", "functools", "logging", "math", "random", "re", "threading", "time", "collections.abc",
                        "concurrent.futures", "dataclasses", "datetime", "typing", "google.api_core",  # functools, threading, futures: 2.6
                        "google.cloud.firestore_v1.async_transaction", "app.core.rc3_step3_store_plan",
                        "app.core.rc3_step3_scope",  # phase 4 (A-07)
                        "app.core.rc3_step3_approvers",  # phase 5 (A-08)
                        "app.core.rc3_step3_link_plan", "app.core.rc3_step3_resolver",  # phase 3 (A-06)
                        "copy", "hashlib", "json",
                        "app.core.rc3_step3_versions", "grpc"}
    calls = {node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
             for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert not calls & {"get_db", "AsyncClient", "Client", "initialize_app", "delete", "update", "batch"}
    assert "get_db" not in source and "firestore" not in {n.split(".")[-1] for n in imported}
    named = re.compile(r"rc3_step3_store(?![A-Za-z0-9_])")  # the store, and not its planner
    users = {p.relative_to(APP).as_posix() for p in APP.rglob("*.py") if p.name != "rc3_step3_store.py"
             and named.search(p.read_text(encoding="utf-8"))}
    # Stream G wave 1 (coordinator decision of 2026-11-30, option B): the K-2 page routes read, list and change through it.
    # E-03 (S3-107, A-19 RR1-I1): the direction handler makes the store for the package's entry point only and never
    # reads through it itself (tests/test_rc3_direction_step3_package.py pins that).
    # C-07 (S3-407A): the render pins make a store for the package's entry point and never read it themselves
    # (tests/test_rc4_render_c07_pins.py pins that they never name ``read_for_package``).
    # E-04b (S3-110): the readiness gate makes a store for the package's entry point only and never reads it itself
    # (tests/test_rc3_step3_gate_package.py pins that it never names ``read_for_package``).
    # First records (M1V-D1, CD-79): the start reads and writes through the store the route gives it, and makes none.
    # CD-103 fix pass (CD103R-Medium-1): the Voice Bible's script drafts make a store for the package's entry point only
    # (``build_for_episode``, after the shared switch and opt-in rule) and never read it themselves.
    assert users == {"api/routes/rc3_step3_records.py", "workers/handlers/rc3_direction_generation.py",
                     "services/rc4_render_pins.py", "services/rc3_step3_gate.py", "services/rc3_step3_first_records.py",
                     "workers/handlers/rc3_voices.py",
                     # Owner decision 2026-12-19: the cards carried from an earlier episode and filled from the story; the
                     # routes hand both the store, and the fill's worker task makes its own.
                     "services/rc3_step3_carry.py", "services/rc3_step3_fill.py", "workers/tasks.py",
                     "services/rc3_place_plan.py"}  # 2026-12-19: the place plan reads heights
    assert named.search("from app.services import rc3_step3_store") and not named.search("import rc3_step3_store_plan")


# --- step 2.2: what was read, as the planner takes it -------------------------------------------------------------


def as_read(db, key=KEY):
    """A record's documents as a read hands them over: the head, and (ID, data) pairs in an order of their own."""
    stored = db.read(key)
    pairs = lambda name: [(f"{d['doc'][n]:06d}", d) for d, n in ((d, "version" if name == "versions" else "n") for d in stored[name])]  # noqa: E731
    return stored, stored["head"], list(reversed(pairs("versions"))), list(reversed(pairs("decisions")))


def test_a_snapshot_is_what_was_read_in_the_order_of_its_numbers_and_nothing_else():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    stored, head, versions_read, decisions_read = as_read(db)
    snap = S.snapshot_of(head, versions_read, decisions_read, None)
    assert snap.stored == stored and snap.repeat is None and snap.errors == []
    assert json.dumps(snap.stored, sort_keys=True) == json.dumps(stored, sort_keys=True)  # 1 and 1.0 are not the same here
    assert snap.stored["head"] is head and all(a is b for a, b in zip(snap.stored["decisions"], [d for _, d in reversed(decisions_read)],
                                                                      strict=True))  # handed on, not copied or converted
    assert S.snapshot_of(None, [], [], None) == S.Snapshot({"head": None, "versions": [], "decisions": []}, None, [])
    asked = {"doc": {"requestId": "request_000001"}, "meta": {"rules": 1}}
    assert S.snapshot_of(head, versions_read, decisions_read, asked).repeat is asked


def test_a_document_at_an_address_it_does_not_belong_to_is_named_and_kept():
    db = approved()
    stored, head, versions_read, decisions_read = as_read(db)
    one = decisions_read[0][1]
    wrong = {
        "a number of five digits": ("decisions", ("00001", one)),
        "a word": ("decisions", ("x", one)),
        "number zero": ("versions", ("000000", one)),
        "another entry's number": ("decisions", ("000099", one)),
        "a version under an entry's number": ("versions", ("000099", one)),
        "no number in it": ("decisions", ("000098", {"doc": {}, "meta": {"rules": 1}})),
        "a number that is true": ("decisions", ("000001", {"doc": {"n": True}, "meta": {"rules": 1}})),
        "not the store's form": ("decisions", ("000097", "x")),
        "number zero, holding version 0": ("versions", ("000000", {"doc": {"version": 0}, "meta": {"rules": 1}})),
        "seven digits, holding entry 1,000,000": ("decisions", ("1000000", {"doc": {"n": 1_000_000}, "meta": {"rules": 1}})),
    }
    for name, (where, item) in wrong.items():
        lists = {"versions": list(versions_read), "decisions": list(decisions_read)}
        lists[where].append(item)
        snap = S.snapshot_of(head, lists["versions"], lists["decisions"], None)
        assert len(snap.errors) == 1 and snap.errors[0].startswith(f"{where}/{item[0]}: "), name
        assert item[1] in snap.stored[where], name  # kept: the planner and M1-3 see it, and refuse
    first = next(d for doc_id, d in decisions_read if doc_id == "000001")
    snap = S.snapshot_of(head, versions_read, [*decisions_read, ("000002", first)], None)  # entry 1 also under 2
    assert snap.errors == ["decisions/000002: holds n 1"] and len(snap.stored["decisions"]) == len(decisions_read) + 1


def test_a_record_is_read_for_a_page_with_what_is_wrong_with_it_and_nothing_repaired():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    stored, head, versions_read, decisions_read = as_read(db)
    read = S.record_read(S.snapshot_of(head, versions_read, decisions_read, None))
    assert (read.exists, read.newer_rules, read.stored_errors, read.seal_errors, read.history_errors) == (True, False, [], [], None)
    assert read.history == P.history_of(stored)
    assert S.record_read(S.snapshot_of(head, versions_read, decisions_read, None), replay=True).history_errors == []
    assert S.record_read(S.snapshot_of(None, [], [], None)) == S.RecordRead(False, None, False, [], [], None)
    orphans = S.record_read(S.snapshot_of(None, versions_read, [], None), replay=True)
    assert (orphans.exists, orphans.stored_errors, orphans.history_errors) == (False, ["a record's versions or entries without its head"], [])
    # a newer code's record: readable, and said to be newer
    newer = copy.deepcopy(head)
    newer["meta"]["rules"] = P.RULES + 1
    read = S.record_read(S.snapshot_of(newer, versions_read, decisions_read, None))
    assert read.exists and read.newer_rules and read.history["head"] == head["doc"]
    # not the store's form: unreadable, said so, and nothing else made of it
    for bad in ({"doc": head["doc"]}, {**head, "updatedAt": 1}, {"doc": head["doc"], "meta": {}}):
        read = S.record_read(S.snapshot_of(bad, versions_read, decisions_read, None), replay=True)
        assert read.exists and read.history is None and read.stored_errors and read.stored_errors[-1].startswith("STORED")
    # a number made a float (preflight P2), and one field more in M1-3's document (P3): the record says so
    for change, seal in ((lambda h: h["doc"].__setitem__("decisions", float(h["doc"]["decisions"])), "SHAPE"),
                         (lambda h: h["doc"].__setitem__("updatedAt", 1), "HEAD")):
        spoiled = copy.deepcopy(head)
        change(spoiled)
        read = S.record_read(S.snapshot_of(spoiled, versions_read, decisions_read, None))  # the seals say it, with no replay
        assert read.exists and read.history is not None and read.seal_errors[:1] == [seal] and read.history_errors is None
        assert S.record_read(S.snapshot_of(spoiled, versions_read, decisions_read, None), replay=True).history_errors
        assert read.history["head"] is spoiled["doc"]  # handed on as read, never repaired


def test_the_read_path_calls_nothing_that_writes():
    tree = ast.parse((SERVICES / "rc3_step3_store.py").read_text(encoding="utf-8"))
    reading = {"snapshot_of", "record_read", "snapshot", "read_record", "read", "_short_value"}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in reading:
            found.add(node.name)
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
                    assert inner.func.attr not in {"set", "create", "update", "delete", "batch", "commit", "add"}, (node.name, inner.func.attr)
    assert found == reading


# --- step 2.3: what may be written over, and what changed since the plan -------------------------------------------


def test_same_is_equal_in_kind_too():
    assert S.same({"a": [1, {"b": "x"}], "c": None}, {"c": None, "a": [1, {"b": "x"}]})
    for a, b in ((1, 1.0), (True, 1), (0, False), ([1, 2], [2, 1]), ({"a": 1}, {"a": 1, "b": 2}), ({"a": [1]}, {"a": [1.0]}),
                 ("1", 1), (None, 0), ([], {}), ({"a": {"b": 2}}, {"a": {"b": 2.0}})):
        assert not S.same(a, b) and not S.same(b, a), (a, b)
    assert S.same(2**62, 2**62) and S.same(1.5, 1.5) and S.same([], []) and S.same({}, {})


def test_what_a_plan_may_write_over_is_the_head_and_the_versions_as_they_were_read():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    stored, head, versions_read, decisions_read = as_read(db)
    snap = S.snapshot_of(head, versions_read, decisions_read, None)
    before = S.written_over(snap, db.root, KEY)
    assert set(before) == {P.record_path(db.root, KEY), *(P.version_path(db.root, KEY, d["doc"]["version"]) for d in stored["versions"])}
    assert all(S.same(before[path], db.docs[path]) for path in before)
    assert S.written_over(S.snapshot_of(None, [], [], None), db.root, KEY) == {}


def test_a_document_that_changed_after_the_plan_is_found():
    db = approved()
    db.change(design("shared.skin", "흰"))  # a pending version, which the next change sets
    planned = through_the_store(db, db.ask("change", ops=[design("shared.build", "큰 키")]))
    writes = planned["writes"]
    snap = S.snapshot_of(*as_read(db)[1:], None)
    before = S.written_over(snap, db.root, KEY)
    now = {w["path"]: (w["path"] in before, copy.deepcopy(before.get(w["path"]))) for w in writes}
    assert S.changed_target(writes, before, now) is None
    head = P.record_path(db.root, KEY)
    created = next(w["path"] for w in writes if w["op"] == "create")
    variants = {
        "a document to be created is there now": {created: (True, {"doc": {}, "meta": {"rules": 1}})},
        "the head is gone": {head: (False, None)},
        "the head changed": {head: (True, {**before[head], "meta": {**before[head]["meta"], "work": 1}})},
        "a number of the head is now a float": {head: (True, {**before[head], "doc": {**before[head]["doc"],
                                                                                    "decisions": float(before[head]["doc"]["decisions"])}})},
    }
    for name, change in variants.items():
        assert S.changed_target(writes, before, {**now, **change}) == next(iter(change)), name
    pending = next(w["path"] for w in writes if w["op"] == "set" and "/versions/" in w["path"])
    changed = copy.deepcopy(before[pending])
    changed["doc"]["state"] = "approved"
    assert S.changed_target(writes, before, {**now, pending: (True, changed)}) == pending
    assert S.changed_target(writes, before, {**now, pending: (False, None)}) == pending
    unknown = [*writes, {"op": "set", "path": f"{head}/versions/000099", "data": P.wrap({})}]
    assert S.changed_target(unknown, before, {**now, f"{head}/versions/000099": (True, {})}) == f"{head}/versions/000099"


def test_each_ending_of_a_write_transaction_makes_its_result(caplog):
    import inspect
    for error, code in ((gexc.Aborted("x"), "Aborted"), (gexc.AlreadyExists("x"), "AlreadyExists"),
                        (gexc.ServiceUnavailable("x"), "ServiceUnavailable"), (gexc.DeadlineExceeded("x"), "DeadlineExceeded"),
                        (S.StoreTimeout("x"), "StoreTimeout")):
        ended = S.result_of_ending(error, 1)  # what the attempt came to; a commit that was sent is the loop's to settle
        assert (ended.outcome, ended.code, ended.detail, ended.attempts) == ("busy", code, {"written": False}, 1)
    assert list(inspect.signature(S.result_of_ending).parameters) == ["exc", "attempts"]  # re-review N8: no "sent" here
    exhausted = chained(ValueError(f"{S._RETRIES_EXHAUSTED}1 attempts."), cause=gexc.Aborted("x"))  # the SDK, max_attempts=1
    assert S.result_of_ending(exhausted, 1) == S.StoreResult("busy", code="Aborted", detail={"written": False}, attempts=1)
    changed = S.result_of_ending(S._Changed("projects/p1/rc3Characters/chr_1"), 1)
    assert (changed.outcome, changed.code, changed.detail) == ("busy", "COLLIDED", {"path": "projects/p1/rc3Characters/chr_1", "written": False})
    caplog.clear()
    refused = S.result_of_ending(gexc.InvalidArgument("too big"), 1)
    assert (refused.outcome, refused.code, refused.defect, refused.detail["error"]) == ("refused", "FIRESTORE_REFUSED", True, "InvalidArgument")
    denied = S.result_of_ending(gexc.PermissionDenied("no"), 1)
    assert (denied.outcome, denied.code, denied.defect) == ("refused", "FIRESTORE_REFUSED", False)
    staged = S.result_of_ending(S.StoreDefect("STORE_WRITES", "x", errors=["e"]), 1)
    assert (staged.outcome, staged.code, staged.defect, staged.detail) == ("refused", "STORE_WRITES", True, {"errors": ["e"]})
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 3  # each defect and refused access is logged
    plan_error = S.result_of_ending(P.PlanError("STALE", "x"), 1)
    assert (plan_error.outcome, plan_error.code, plan_error.defect) == ("refused", "STALE", False)
    rollback = chained(gexc.InternalServerError("rollback failed"), context=S._Changed("p"))
    assert S.result_of_ending(rollback, 1).code == "COLLIDED"  # the earliest error decides
    for unknown in (RuntimeError("x"), KeyError("x")):
        with pytest.raises(type(unknown)):
            S.result_of_ending(unknown, 1)


# --- step 2.4 and its review: retries, commits that may be stored, time ----------------------------------------------


class Loop:
    """A store whose reads, write transactions and settling readings are the test's: records in memory, a clock that moves
    only by the waits, and the waits and draws it was asked for. A write behaviour gets (loop, writes, sent). ``now``: the
    server's clock (fixed unless a test gives one that moves: the time is what tells one call's request record from
    another's)."""

    def __init__(self, db, write, draw=lambda a, b: b, read=None, record=None, now=lambda: NOW, project=None):
        self.db, self.clock, self.waits, self.limits, self.reads, self.record_reads = db, 0.0, [], [], 0, 0
        self.project = {} if project is None else project  # phase 4: the project's document, as a snapshot reads it
        self.store = S.Rc3Step3Store(object(), now=now, monotonic=lambda: self.clock, sleep=self.sleep, draw=self.draw,
                                     approvers=(OWNER_ID,))  # phase 5: the tests' owner is the one approver
        self._draw, self._write, self._read, self._record = draw, write, read, record
        self.store._snapshot, self.store._write, self.store._read_now = self.snapshot, self.write, self.read_now

    def draw(self, a, b):
        self.limits.append(b)
        return self._draw(a, b)

    async def sleep(self, seconds):
        self.waits.append(seconds)
        self.clock += seconds

    async def snapshot(self, root, key, request_id=None):
        self.reads += 1
        if self._read is not None:
            self._read(self, self.reads)
        base = P.record_path(root, key)
        under = lambda name: [(p.rsplit("/", 1)[1], copy.deepcopy(d)) for p, d in self.db.docs.items() if p.startswith(f"{base}/{name}/")]  # noqa: E731
        asked = P.request_path(root, key, request_id) if request_id else None
        repeat = self.db.docs.get(asked) if asked else None
        present = [p for p in self.db.docs if p == base or p.startswith(f"{base}/versions/") or p.startswith(f"{base}/decisions/")]
        present += [asked] if repeat is not None else []
        pin = self.db.docs.get(SC.pin_path(P.episode_of(root))) if not P.from_series(root) else None
        present += [SC.pin_path(P.episode_of(root))] if pin is not None else []
        scope = None if P.from_series(root) else (copy.deepcopy(self.project), copy.deepcopy(pin))
        link = None if P.from_series(root) else self.db.docs.get(P.link_path(root, key))  # phase 3
        present += [P.link_path(root, key)] if link is not None else []
        return S.snapshot_of(copy.deepcopy(self.db.docs.get(base)), under("versions"), under("decisions"), copy.deepcopy(repeat),
                             present=present, scope=scope, link=copy.deepcopy(link))

    async def write(self, writes, before, sent, watched=None):
        self.watched = watched
        self._write(self, writes, sent)

    async def read_now(self, paths):
        """The reading that settles a commit in doubt: the request record and what the commits would create, at one moment."""
        self.record_reads += 1
        if self._record is not None:
            self._record(self, self.record_reads)
        return {path: copy.deepcopy(self.db.docs.get(path)) for path in paths}

    def commit(self, writes):
        self.db.commit({"writes": writes})

    async def submit(self, request, by=OWNER):
        return await self.store.submit(raw(request), root=self.db.root, by=by)


def run(coroutine):
    import asyncio
    return asyncio.run(coroutine)


def committed(loop, writes, sent):
    sent.append(True)
    loop.commit(writes)


def before_commit(error):
    def write(loop, writes, sent):
        raise error
    return write


def sent_then(error, stored=False, times=None):
    """The commit is handed to Firestore and then ``error`` comes back; ``stored``: it was applied all the same."""
    count = []

    def write(loop, writes, sent):
        count.append(True)
        if times is not None and len(count) > times:
            return committed(loop, writes, sent)
        sent.append(True)
        if stored:
            loop.commit(writes)
        raise error
    return write


def change(loop):
    return loop.db.ask("change", ops=[design("shared.build", "큰 키")])


def test_the_waits_before_each_attempt_and_their_limits():
    asked = []
    draw = lambda a, b: asked.append((a, b)) or b  # noqa: E731
    assert S.wait_before(1, 20, draw) == 0.0 and asked == []  # the first never waits
    assert [S.wait_before(n, 20, draw) for n in range(2, 9)] == [2.0, 4.0, 8.0, 8.0, 8.0, 8.0, 8.0]
    assert all(a == 0.0 for a, _ in asked)
    assert S.wait_before(9, 20, draw) is None and S.wait_before(2, 0, draw) is None and S.wait_before(2, -1, draw) is None
    assert S.wait_before(4, 3.5, draw) == 3.5  # never beyond the time that is left
    assert (S.ATTEMPTS, S.FIRST_WAIT_S, S.MAX_WAIT_S, S.DEADLINE_S, S.CALL_S, S.TOTAL_S) == (8, 2.0, 8.0, 20.0, 10.0, 40.0)


def test_the_default_clock_wait_and_draw_are_the_real_ones():
    import asyncio
    import random
    import time
    store = S.Rc3Step3Store(object())
    assert (store._draw, store._sleep, store._monotonic) == (random.uniform, asyncio.sleep, time.monotonic)  # the wait is random


def test_a_collision_before_the_commit_is_tried_again_from_a_fresh_read_and_plan():
    tries = []

    def write(loop, writes, sent):
        tries.append(writes)
        if len(tries) == 1:
            raise S._Changed(writes[0]["path"])
        committed(loop, writes, sent)

    loop = Loop(approved(), write)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail, result.attempts, loop.reads, loop.limits, loop.record_reads) == ("written", {}, 2, 2, [2.0], 0)
    assert P.versions.history_errors(loop.db.history()) == []


def test_a_change_that_met_anothers_commit_is_stale_when_planned_again():
    def write(loop, writes, sent):
        other = loop.db.ask("change", ops=[design("shared.skin", "흰")])
        loop.db.commit(through_the_store(loop.db, other, now=NOW + timedelta(seconds=1)))  # another commits first
        raise S._Changed(writes[0]["path"])

    loop = Loop(approved(), write)
    decisions = loop.db.history()["head"]["decisions"]
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.attempts) == ("refused", "STALE", 1)  # never rewritten as another request
    assert loop.db.history()["head"]["decisions"] == decisions + 1  # the other's, and not this one's


def test_the_attempts_and_the_time_are_used_up_then_busy(caplog):
    for write, detail, record_reads in (
            (before_commit(gexc.Aborted("collided again")), {"written": False}, 0),  # never sent: not written
            (sent_then(gexc.Aborted("the commit collided")), {"written": "unknown", "commit": "Aborted", "then": "Aborted"}, 8)):
        loop = Loop(approved(), write, draw=lambda a, b: 0.0)  # no wait at all: 8 attempts
        before = copy.deepcopy(loop.db.docs)
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.detail, result.attempts) == (
            "busy", "Aborted" if detail == {"written": False} else "IN_DOUBT", detail, 8)
        assert loop.limits == [2.0, 4.0, 8.0, 8.0, 8.0, 8.0, 8.0] and loop.db.docs == before and loop.record_reads == record_reads
    assert any(r.levelname == "WARNING" and "busy Aborted after 8 write attempts" in r.getMessage() for r in caplog.records)
    assert any(r.levelname == "WARNING" and "busy IN_DOUBT after 8 write attempts" in r.getMessage() for r in caplog.records)
    longest = Loop(approved(), before_commit(gexc.Aborted("x")))  # every wait its longest: 2 + 4 + 8, then the 6 s left
    result = run(longest.submit(change(longest)))
    assert (result.outcome, result.attempts, longest.waits, longest.clock) == ("busy", 5, [2.0, 4.0, 8.0, 6.0], 20.0)


@pytest.mark.parametrize("error", [gexc.ServiceUnavailable("the answer was lost"), gexc.Aborted("the resent commit's answer"),
                                   gexc.DeadlineExceeded("no answer in time"), S.StoreTimeout("abandoned"),
                                   gexc.InvalidArgument("a strange answer to a resend"), RuntimeError("an unknown answer")],
                         ids=lambda e: type(e).__name__)
def test_a_stored_commit_is_written_whatever_error_came_back(error):
    """Review finding 1: whatever the SDK answered after the commit was sent, even an Aborted to its own resend, a commit
    that was stored is ``written``, settled by its request record, once."""
    loop = Loop(approved(), sent_then(error, stored=True, times=1))
    request = change(loop)
    result = run(loop.submit(request))
    assert (result.outcome, result.detail, result.attempts, loop.reads, loop.record_reads) == (
        "written", {"found": "its request record", "notes": "not kept"}, 1, 1, 1)
    assert result.answer == loop.db.docs[P.request_path(loop.db.root, KEY, request["requestId"])]["doc"]["answer"]
    assert run(loop.submit(request)).outcome == "repeat"  # and after that, a repeat like any other


def test_an_answered_failure_after_sending_proves_nothing_and_stays_in_doubt(caplog):
    """Re-review N1: an answer after the commit was sent may be the answer to the transport's second sending of it, so no
    answer, and no record at one reading, is taken as "not written"."""
    loop = Loop(approved(), sent_then(gexc.Aborted("collided at the commit"), times=1))
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail, result.attempts, loop.record_reads) == ("written", {}, 2, 1)  # the second wrote it
    for error, then in ((gexc.InvalidArgument("refused"), "FIRESTORE_REFUSED"), (gexc.PermissionDenied("no"), "FIRESTORE_REFUSED"),
                        (gexc.AlreadyExists("x"), "AlreadyExists")):
        loop = Loop(approved(), sent_then(error), draw=lambda a, b: 0.0)
        before = copy.deepcopy(loop.db.docs)
        caplog.clear()
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.detail) == (
            "busy", "IN_DOUBT", {"written": "unknown", "commit": type(error).__name__, "then": then}), error
        assert loop.db.docs == before
        if then == "FIRESTORE_REFUSED":  # refused at once, and logged as Firestore's refusal
            assert result.attempts == 1 and any("Firestore refused a write" in r.getMessage() for r in caplog.records)
    # the reviewer's ordering: the resend is answered Aborted, the record is not there at the settling reading, and the first
    # sending is applied after it. The next reading finds this call's own record: written, never "repeat"
    late = []

    def write(loop, writes, sent):
        sent.append(True)
        late.append(writes)
        raise gexc.Aborted("the answer to the transport's second sending")

    def applied_late(loop, n):
        if n == 2 and late:
            loop.commit(late[0])

    loop = Loop(approved(), write, read=applied_late)
    request = change(loop)
    result = run(loop.submit(request))
    assert (result.outcome, result.detail, result.attempts, loop.reads, loop.record_reads) == (
        "written", {"found": "its request record", "notes": "not kept"}, 1, 2, 1)
    assert sum("/requests/" in p for p in loop.db.docs) == 1 + sum("/requests/" in p for p in approved().docs)
    # and when the first sending is applied only after the attempts ran out: in doubt, never "not written"; the same
    # request sent again (another call) is then a repeat, the stored answer
    late.clear()
    loop = Loop(approved(), write, draw=lambda a, b: 0.0)
    result = run(loop.submit(request))
    assert (result.outcome, result.code, result.detail["written"], result.attempts) == ("busy", "IN_DOUBT", "unknown", 8)
    loop.commit(late[0])
    loop._write = committed
    again = run(loop.submit(request))
    assert (again.outcome, again.attempts) == ("repeat", 0)


def test_a_commit_without_an_answer_and_no_record_stays_in_doubt_until_settled():
    # the next attempt writes: the first could not also be stored (both create the request record and set the head)
    loop = Loop(approved(), sent_then(gexc.DeadlineExceeded("no answer"), times=1))
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail, result.attempts) == ("written", {}, 2)
    # the first is stored late, after its record was read: the next reading finds it, and it is this request's write
    late = []

    def write(loop, writes, sent):
        sent.append(True)
        late.append(writes)
        raise gexc.ServiceUnavailable("no answer")

    def applied_late(loop, n):
        if n == 2 and late:
            loop.commit(late[0])

    loop = Loop(approved(), write, read=applied_late)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail["found"], result.attempts, loop.reads) == ("written", "its request record", 1, 2)


def test_a_doubt_is_settled_as_not_written_only_when_a_reading_proves_it():
    """Re-review N5: another's commit took the number of the entry this commit would create, and this request has no
    record: this commit can never be applied (its create of that entry would be refused), so it is no longer in doubt."""
    def write(loop, writes, sent):
        sent.append(True)
        other = loop.db.ask("change", ops=[design("shared.skin", "흰")])
        loop.db.commit(through_the_store(loop.db, other, now=NOW + timedelta(seconds=1)))
        raise gexc.DeadlineExceeded("no answer")

    def unreadable(loop, n):
        raise gexc.ServiceUnavailable("unreadable")

    for record, record_reads in ((None, 1), (unreadable, 1)):
        # settled at once by the settling reading; or, that reading failing, by the next reading of the record
        loop = Loop(approved(), write, record=record)
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.attempts, loop.record_reads) == ("refused", "STALE", 1, record_reads)
    # a created record: another request made it meanwhile, and this one has no record: EXISTS, plainly
    theirs = Db()
    theirs.ids = 100  # its own request ID
    theirs.create(person(), by=MODEL)

    def made_by_another(loop, writes, sent):
        sent.append(True)
        loop.db.docs.update(copy.deepcopy(theirs.docs))
        raise gexc.DeadlineExceeded("no answer")

    loop = Loop(Db(), made_by_another)
    result = run(loop.submit(loop.db.ask("create", content=person())))
    assert (result.outcome, result.code, result.attempts) == ("refused", "EXISTS", 1)
    # nothing proves it: the doubt stays to the end
    loop = Loop(approved(), sent_then(gexc.DeadlineExceeded("no answer")), draw=lambda a, b: 0.0)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.attempts) == ("busy", "IN_DOUBT", 8)


def test_while_a_commit_is_in_doubt_no_result_says_not_written(caplog):
    # the attempts run out
    loop = Loop(approved(), sent_then(gexc.ServiceUnavailable("no answer")), draw=lambda a, b: 0.0)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["written"], result.attempts) == ("busy", "IN_DOUBT", "unknown", 8)
    # the record cannot be read
    def unreadable(loop, n):
        raise gexc.ServiceUnavailable("cannot read it")

    loop = Loop(approved(), sent_then(gexc.Aborted("x")), record=unreadable, draw=lambda a, b: 0.0)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["written"]) == ("busy", "IN_DOUBT", "unknown")
    # a later read Firestore refuses: in doubt all the same
    def refused_read(loop, n):
        if n == 2:
            raise gexc.PermissionDenied("no")

    loop = Loop(approved(), sent_then(gexc.DeadlineExceeded("x")), read=refused_read)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["then"]) == ("busy", "IN_DOUBT", "FIRESTORE_REFUSED")
    # an unknown error after the commit was sent is never raised as if nothing were stored
    caplog.clear()
    loop = Loop(approved(), sent_then(RuntimeError("an unknown answer")))
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["written"]) == ("busy", "IN_DOUBT", "unknown")
    assert any(r.levelname == "ERROR" and "an unknown error while a commit is in doubt" in r.getMessage() for r in caplog.records)
    # re-review N6 (M15): a refusal before a later commit's staging, while an earlier commit is in doubt
    for error, then in ((gexc.PermissionDenied("no"), "FIRESTORE_REFUSED"), (gexc.InvalidArgument("x"), "FIRESTORE_REFUSED"),
                        (S.StoreDefect("STORE_WRITES", "x"), "STORE_WRITES")):
        tries = []

        def write(loop, writes, sent, error=error):
            tries.append(True)
            if len(tries) == 1:
                sent.append(True)
                raise gexc.DeadlineExceeded("no answer")
            raise error  # before staging: nothing of this attempt sent

        loop = Loop(approved(), write)
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.detail, result.attempts) == (
            "busy", "IN_DOUBT", {"written": "unknown", "commit": "DeadlineExceeded", "then": then}, 2), error
    # re-review N6 (M16): a refusal at the commit, with the settling reading failing
    loop = Loop(approved(), sent_then(gexc.InvalidArgument("refused")), record=unreadable)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        "busy", "IN_DOUBT", {"written": "unknown", "commit": "InvalidArgument", "then": "FIRESTORE_REFUSED"}, 1)


def test_an_unknown_error_while_a_commit_is_in_doubt_is_an_uncertain_result(caplog):
    """Re-review N4: an error the store does not know is a bug; while a commit of this call may be stored it is logged and
    the request ends busy / IN_DOUBT, for a raise would say nothing of what is stored. With nothing that can be stored, it
    is raised as it is."""
    for where in ("read", "write"):
        def read(loop, n):
            if where == "read" and n == 2:
                raise KeyError("a bug")

        tries = []

        def write(loop, writes, sent):
            tries.append(True)
            if len(tries) == 1:
                sent.append(True)
                raise gexc.DeadlineExceeded("no answer")
            raise KeyError("a bug")  # before staging

        caplog.clear()
        loop = Loop(approved(), write, read=read)
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.detail) == (
            "busy", "IN_DOUBT", {"written": "unknown", "commit": "DeadlineExceeded", "then": "KeyError"}), where
        assert any(r.levelname == "ERROR" and "an unknown error while a commit is in doubt" in r.getMessage() for r in caplog.records)
    loop = Loop(approved(), before_commit(RuntimeError("a bug")))  # before any commit: raised as it is, nothing to say
    with pytest.raises(RuntimeError) as raised:
        run(loop.submit(change(loop)))
    assert not getattr(raised.value, "__notes__", None)
    # sent, and proven never applied (another's entry took its number): nothing can be stored, so the bug is raised
    def write(loop, writes, sent):
        sent.append(True)
        other = loop.db.ask("change", ops=[design("shared.skin", "흰")])
        loop.db.commit(through_the_store(loop.db, other, now=NOW + timedelta(seconds=1)))
        raise RuntimeError("a bug at the commit")

    loop = Loop(approved(), write)
    with pytest.raises(RuntimeError):
        run(loop.submit(change(loop)))


def test_a_record_held_by_another_request_means_this_commit_was_not_stored():
    def write(loop, writes, sent):
        sent.append(True)
        asked = next(w for w in writes if "/requests/" in w["path"])
        other = copy.deepcopy(asked["data"])
        other["doc"]["hash"] = "another request's"
        loop.db.docs[asked["path"]] = other
        raise gexc.Aborted("the commit met another's record")

    loop = Loop(approved(), write)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.attempts) == ("refused", "REQUEST_MISMATCH", 1)


def test_a_repeat_is_answered_even_on_a_record_with_a_stray_document(caplog):
    """Review finding 7: the same request again gets its stored answer; a new one is refused STORED; both are logged."""
    loop = Loop(approved(), committed)
    request = change(loop)
    assert run(loop.submit(request)).outcome == "written"
    stray = copy.deepcopy(next(d for p, d in loop.db.docs.items() if "/decisions/" in p))
    loop.db.docs[f"{P.record_path(loop.db.root, KEY)}/decisions/x"] = stray
    caplog.clear()
    assert run(loop.submit(request)).outcome == "repeat"
    refused = run(loop.submit(change(loop)))
    assert (refused.outcome, refused.code, refused.detail["errors"]) == ("refused", "STORED", ["decisions/x: not the number of a document"])
    assert sum("do not belong" in r.getMessage() for r in caplog.records if r.levelname == "ERROR") == 2


def test_a_read_that_is_not_answered_is_tried_again():
    def read(loop, n):
        if n == 1:
            raise gexc.ServiceUnavailable("the read was not answered")

    loop = Loop(approved(), committed, read=read)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.attempts, loop.reads) == ("written", 1, 2)  # one write transaction, two reads


def test_a_refusal_or_a_defect_before_the_commit_is_never_tried_again():
    for error, code, defect in ((gexc.InvalidArgument("too big"), "FIRESTORE_REFUSED", True), (gexc.PermissionDenied("no"), "FIRESTORE_REFUSED", False),
                                (S.StoreDefect("STORE_WRITES", "x"), "STORE_WRITES", True)):
        loop = Loop(approved(), before_commit(error))
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.defect, result.attempts, loop.reads, loop.record_reads) == (
            "refused", code, defect, 1, 1, 0)
    loop = Loop(approved(), committed)
    for request, code in ((loop.db.ask("change", ops=[design("shared.build", "큰 키")], decisions=1), "STALE"),
                          (loop.db.ask("approve"), "SESSION_REF")):  # phase 5: no session reference was given
        result = run(loop.submit(request))
        assert (result.outcome, result.code, result.attempts) == ("refused", code, 0)


def test_each_request_leaves_one_line_of_its_timing(caplog):
    loop = Loop(approved(), committed)
    caplog.set_level("INFO", logger=S.logger.name)
    run(loop.submit(change(loop)))
    lines = [r.getMessage() for r in caplog.records if r.name == S.logger.name]
    assert len(lines) == 1 and " written  after 1 write attempts in " in lines[0]


# --- the time of each Firestore operation (review finding 2) --------------------------------------------------------


def test_an_operation_is_abandoned_at_its_time_and_never_waited_for():
    import asyncio
    import time

    async def answers():
        return "answer"

    async def hangs_and_cleans_up_slowly():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(30)  # like the SDK's rollback after a cancelled commit
            raise

    async def main():
        assert await S.bounded(answers, 1.0) == "answer"
        started = time.monotonic()
        with pytest.raises(S.StoreTimeout):
            await S.bounded(hangs_and_cleans_up_slowly, 0.05)
        took = time.monotonic() - started
        with pytest.raises(S.StoreTimeout):
            await S.bounded(answers, 0)  # no time left: not even begun
        inner = []

        async def watched():
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                inner.append("cancelled")
                raise

        outer = asyncio.ensure_future(S.bounded(watched, 30))
        await asyncio.sleep(0.01)
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        await asyncio.sleep(0.01)
        return took, list(inner)  # taken here: when the run ends, asyncio cancels whatever is left, and that would not count

    took, inner = run(main())
    assert took < 0.5 and inner == ["cancelled"]  # 0.05 s asked: not the 30 s of the cleanup


def test_one_operation_is_given_call_s_and_never_more_than_is_left_of_total_s():
    clock = [0.0]
    store = S.Rc3Step3Store(object(), monotonic=lambda: clock[0])
    for now, limit in ((0.0, 10.0), (25.0, 10.0), (30.0, 10.0), (35.0, 5.0), (39.5, 0.5), (40.0, 0.0), (45.0, -5.0)):
        clock[0] = now
        assert store._limit(0.0) == limit, now  # from 30 s on, what is left of TOTAL_S, not CALL_S


def test_no_firestore_operation_of_a_request_runs_past_its_time(monkeypatch):
    """Each read, write transaction and settling reading is given at most CALL_S, and never past TOTAL_S from the start;
    with every one of them hanging, a request ends within TOTAL_S on its own clock."""
    asked = []

    def write(loop, writes, sent):
        raise AssertionError("not reached")

    loop = Loop(approved(), write, draw=lambda a, b: 0.0)

    async def hangs(operation, seconds):
        asked.append((loop.clock, seconds))
        if seconds <= 0:
            raise S.StoreTimeout("no time left")
        loop.clock += seconds  # the whole time it was given
        raise S.StoreTimeout("no answer")

    monkeypatch.setattr(S, "bounded", hangs)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["written"], result.attempts) == ("busy", "StoreTimeout", False, 0)
    assert asked and all(0 < seconds <= S.CALL_S and started + seconds <= S.TOTAL_S for started, seconds in asked)
    assert all(started < S.DEADLINE_S for started, _ in asked) and loop.clock <= S.TOTAL_S
    # a write abandoned once its commit was sent: in doubt, settled by the request record
    calls = []

    async def write_hangs_after_sending(operation, seconds):
        calls.append(seconds)
        result = await operation()
        if len(calls) == 2:  # the write transaction: staged and sent, stored, then no answer in time
            loop.commit(pending[0])
            raise S.StoreTimeout("no answer")
        return result

    pending = []
    loop = Loop(approved(), lambda loop, writes, sent: (sent.append(True), pending.append(writes)))
    monkeypatch.setattr(S, "bounded", write_hangs_after_sending)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail.get("found")) == ("written", "its request record")


def test_a_broken_history_is_refused_and_logged_as_an_error(caplog):
    """A record whose log no longer makes its head (here a number made a float, preflight P2) is refused HISTORY, never
    repaired, and said loudly in the log."""
    loop = Loop(approved(), committed)
    request = change(loop)  # asked of the record as it was
    head = P.record_path(loop.db.root, KEY)
    loop.db.docs[head]["doc"]["decisions"] = float(loop.db.docs[head]["doc"]["decisions"])
    before = copy.deepcopy(loop.db.docs)
    caplog.clear()
    result = run(loop.submit(request))
    assert (result.outcome, result.code, result.attempts) == ("refused", "HISTORY", 0) and loop.db.docs == before
    assert any(r.levelname == "ERROR" and "refused, nothing written: HISTORY" in r.getMessage() for r in caplog.records)


# --- the re-review of step 2.4: commits in doubt, calls of one request, time ------------------------------------------


def _record_at(record):
    """The place of the time in a request record."""
    return record["doc"]["at"]


def test_a_commit_in_doubt_is_told_by_its_record_and_settled_only_by_what_it_would_create():
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    planned = through_the_store(db, request)
    at = P.request_path(db.root, KEY, request["requestId"])
    doubt = S.doubt_of(planned["writes"], at, "Aborted")
    assert doubt.cause == "Aborted" and doubt.record == next(w["data"] for w in planned["writes"] if w["path"] == at)
    assert doubt.creates == {w["path"] for w in planned["writes"] if w["op"] == "create"} - {at}
    entry = next(p for p in doubt.creates if "/decisions/" in p)
    # told apart by what it planned, in kind too, its time included
    assert S.is_mine(copy.deepcopy(doubt.record), [doubt]) and not S.is_mine(None, [doubt]) and not S.is_mine(doubt.record, [])
    later = copy.deepcopy(doubt.record)
    later["doc"]["at"] = S.server_time(lambda: NOW + timedelta(microseconds=1))
    assert _record_at(later) != _record_at(doubt.record) and not S.is_mine(later, [doubt])  # another call of the same request
    assert S.is_mine(later, [doubt, S.Doubt("DeadlineExceeded", later, doubt.creates)])  # one of this call's commits
    # settled only by what it would create: an entry, a version or a head there means it can never be applied
    assert S.still_in_doubt([doubt], set()) == [doubt] and S.still_in_doubt([doubt], {entry}) == []
    assert S.still_in_doubt([doubt], {P.record_path(db.root, KEY)}) == [doubt]  # set, not created: proves nothing
    assert S.still_in_doubt([doubt], {f"{entry}0", at}) == [doubt]  # another address; its own record is not read here
    nothing = S.doubt_of([w for w in planned["writes"] if w["path"] != at], at, "x")
    assert nothing.record is None and not S.is_mine(doubt.record, [nothing])


def test_this_calls_own_commit_is_written_and_another_calls_of_the_same_request_is_a_repeat():
    """Re-review N3: the request record found after this call's commit failed is told apart by its time. The one this call
    planned is this call's write (``written``, found); one stored by another call of the same request is a ``repeat``,
    whether found at once or at a later reading, and nothing is stored twice."""
    ticks = iter(range(1, 10_000))
    moving = lambda: NOW + timedelta(microseconds=next(ticks))  # noqa: E731 - each plan its own time, as on a server

    def other_call_commits_first(loop, writes, sent):
        sent.append(True)
        loop.db.commit(through_the_store(loop.db, request, now=NOW + timedelta(seconds=5)))  # the same request, another call
        raise gexc.Aborted("this call's commit met the other call's record")

    loop = Loop(approved(), other_call_commits_first, now=moving)
    request = change(loop)
    entries = len(loop.db.history()["decisions"])
    result = run(loop.submit(request))
    stored = loop.db.docs[P.request_path(loop.db.root, KEY, request["requestId"])]
    assert (result.outcome, result.detail, result.attempts, loop.record_reads) == ("repeat", {}, 1, 1)
    assert result.answer == stored["doc"]["answer"] and len(loop.db.history()["decisions"]) == entries + 1
    # found at a later reading (the settling reading failed): the same
    def unreadable(loop, n):
        raise gexc.ServiceUnavailable("unreadable")

    loop = Loop(approved(), other_call_commits_first, now=moving, record=unreadable)
    request = change(loop)
    result = run(loop.submit(request))
    assert (result.outcome, result.attempts, loop.reads) == ("repeat", 1, 2)
    # this call's own commit, its answer lost: written, found
    loop = Loop(approved(), sent_then(gexc.ServiceUnavailable("the answer was lost"), stored=True, times=1), now=moving)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail) == ("written", {"found": "its request record", "notes": "not kept"})


def test_a_record_held_by_another_request_ends_every_doubt_of_this_call():
    """No commit of this call can be applied once another request holds its ID (each creates that record): refused, plainly."""
    tries = []

    def write(loop, writes, sent):
        tries.append(True)
        sent.append(True)
        if len(tries) == 1:
            asked = next(w for w in writes if "/requests/" in w["path"])
            pending.append((asked["path"], copy.deepcopy(asked["data"])))
            raise gexc.DeadlineExceeded("no answer")

    def unreadable(loop, n):
        path, other = pending[0]
        other["doc"]["hash"] = "another request's"
        loop.db.docs[path] = other  # another request takes the ID before the next reading
        raise gexc.ServiceUnavailable("unreadable")

    pending = []
    loop = Loop(approved(), write, record=unreadable)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.attempts, len(tries)) == ("refused", "REQUEST_MISMATCH", 1, 1)


def test_the_settling_reading_is_bounded_in_time(monkeypatch):
    """Re-review N6 (M28): the reading that settles a commit in doubt is cut off at its time like every other operation."""
    import asyncio
    monkeypatch.setattr(S, "CALL_S", 0.05)
    loop = Loop(approved(), sent_then(gexc.DeadlineExceeded("no answer")), draw=lambda a, b: 0.0)
    settling = []

    async def hangs(paths):
        settling.append(paths)
        await asyncio.sleep(30)

    loop.store._read_now = hangs

    async def main():
        return await asyncio.wait_for(loop.submit(change(loop)), 5)

    result = run(main())
    assert (result.outcome, result.code, result.attempts, len(settling)) == ("busy", "IN_DOUBT", 8, 8)
    assert all(paths[0].endswith(f"/requests/{paths[0].rsplit('/', 1)[1]}") and any("/decisions/" in p for p in paths)
               for paths in settling)  # its record, and what its commit would create


def test_a_snapshot_and_a_page_read_are_bounded_in_time(monkeypatch):
    """Re-review N7 and N6 (M29): ``snapshot`` called on its own, and ``read_record``, give up at CALL_S."""
    import asyncio
    import time
    monkeypatch.setattr(S, "CALL_S", 0.05)
    store = S.Rc3Step3Store(object())

    async def hangs(root, key, request_id=None):
        await asyncio.sleep(30)

    store._snapshot = hangs

    async def main():
        took = []
        for call in (lambda: store.snapshot(PROJECT, KEY), lambda: store.snapshot(PROJECT, KEY, "request_1"),
                     lambda: store.read_record(PROJECT, KEY), lambda: store.read_record(PROJECT, KEY, replay=True)):
            started = time.monotonic()
            with pytest.raises(S.StoreTimeout):
                await asyncio.wait_for(call(), 5)
            took.append(time.monotonic() - started)
        return took

    assert all(took < 1 for took in run(main()))


def test_an_operation_that_ran_out_of_time_is_cancelled():
    """Re-review N2 (M30): an operation cut off at its time is cancelled, so a write transaction still reading never goes on
    to stage and send its commit after the store has answered that nothing of that attempt was sent."""
    import asyncio

    async def main():
        seen = []

        async def reads_then_would_commit():
            try:
                await asyncio.sleep(30)  # a read inside the write transaction that has not answered
            except asyncio.CancelledError:
                seen.append("cancelled")
                raise
            seen.append("staged and sent")

        with pytest.raises(S.StoreTimeout):
            await S.bounded(reads_then_would_commit, 0.05)
        for _ in range(5):
            await asyncio.sleep(0.01)
        return list(seen)  # taken here: when the run ends, asyncio cancels whatever is left, and that would not count

    assert run(main()) == ["cancelled"]


def test_a_commit_of_an_earlier_attempt_of_this_call_is_still_this_calls():
    """Every commit of this call in doubt is kept, not only the latest: the first attempt's, applied late, is found by a
    later reading as this call's own (``written``), though the attempts after it planned at other times."""
    ticks = iter(range(1, 10_000))
    late = []

    def write(loop, writes, sent):
        sent.append(True)
        late.append(writes)
        raise gexc.DeadlineExceeded("no answer")

    def first_applied_late(loop, n):
        if n == 3:
            loop.commit(late[0])

    loop = Loop(approved(), write, read=first_applied_late, now=lambda: NOW + timedelta(microseconds=next(ticks)))
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.detail.get("found"), result.attempts, loop.reads) == ("written", "its request record", 2, 3)
    first, second = (next(w["data"] for w in writes if "/requests/" in w["path"]) for writes in late)
    assert _record_at(first) != _record_at(second)  # the two attempts planned at different times


def test_a_planner_refusal_while_a_commit_is_in_doubt_is_in_doubt():
    """While a commit of this call is in doubt and no reading has settled it, a refusal on a later reading (the record broke
    meanwhile: HISTORY; a document came to stand where it does not belong: STORED) is never a plain "refused, not
    written": nothing read proves that commit can never be applied (neither touches what it would create)."""
    for spoil, then in (("a number made a float", "HISTORY"), ("a stray document", "STORED")):
        def write(loop, writes, sent):
            sent.append(True)
            raise gexc.DeadlineExceeded("no answer")

        def spoiled(loop, n, spoil=spoil):
            if n == 2:
                head = P.record_path(loop.db.root, KEY)
                if spoil == "a number made a float":
                    loop.db.docs[head]["doc"]["decisions"] = float(loop.db.docs[head]["doc"]["decisions"])
                else:
                    loop.db.docs[f"{head}/decisions/x"] = copy.deepcopy(next(d for p, d in loop.db.docs.items() if "/decisions/" in p))

        loop = Loop(approved(), write, read=spoiled)
        result = run(loop.submit(change(loop)))
        assert (result.outcome, result.code, result.detail, result.attempts) == (
            "busy", "IN_DOUBT", {"written": "unknown", "commit": "DeadlineExceeded", "then": then}, 1), spoil


# --- the third review of step 2.4: F1 (an error of planning or of the clock while a commit is in doubt), F4 (time) --------


def _sent_no_answer(stored):
    def write(loop, writes, sent):
        sent.append(True)
        if stored:
            loop.commit(writes)
        raise gexc.DeadlineExceeded("no answer")
    return write


def _planner_that_fails(monkeypatch, *, after=1, when=lambda given: True):
    """The planner raises an error it should never raise (a bug), on every call after the first ``after`` for which
    ``when(given)`` holds; the calls are counted."""
    real, calls = S.plan_request, []

    def plan(request, **given):
        calls.append(given.get("repeat") is not None)
        if len(calls) > after and when(given):
            raise KeyError("a planner bug")
        return real(request, **given)

    monkeypatch.setattr(S, "plan_request", plan)
    return calls


def test_an_error_of_planning_while_a_commit_is_in_doubt_is_an_uncertain_result(monkeypatch, caplog):
    """Review F1 (a): attempt 1's commit is sent and unanswered, nothing settles it, and on the next attempt the planner
    raises an error it should never raise. The request ends busy / IN_DOUBT and the error is logged: never raised, never a
    "refused" or a success."""
    _planner_that_fails(monkeypatch)
    loop = Loop(approved(), _sent_no_answer(stored=False))
    before = copy.deepcopy(loop.db.docs)
    caplog.clear()
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        "busy", "IN_DOUBT", {"written": "unknown", "commit": "DeadlineExceeded", "then": "KeyError"}, 1)
    assert loop.db.docs == before
    assert any(r.levelname == "ERROR" and "an unknown error while a commit is in doubt" in r.getMessage() for r in caplog.records)


def test_a_clock_without_its_zone_while_a_commit_is_in_doubt_is_an_uncertain_result():
    """Review F1 (c): the server's clock gives a time without its zone on the next attempt, while attempt 1's commit is in
    doubt: busy / IN_DOUBT, not raised."""
    ticks = []

    def clock():
        ticks.append(True)
        return NOW if len(ticks) == 1 else NOW.replace(tzinfo=None)

    loop = Loop(approved(), _sent_no_answer(stored=False), now=clock)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail["written"], result.detail["then"]) == ("busy", "IN_DOUBT", "unknown", "ValueError")


def test_this_calls_own_stored_commit_is_written_whatever_planning_would_do(monkeypatch):
    """Review F1 (a2) and (b): this call's commit WAS stored and its answer lost. Whether the settling reading finds this
    call's record (b) or, that reading failing, the next reading does (a2), the answer is ``written`` (found), taken from
    what this call planned: nothing is planned again, so no error of planning can stand in its way. Sent again, it is a
    repeat like any other."""
    for settling_reading_fails in (False, True):
        calls = _planner_that_fails(monkeypatch)

        def unreadable(loop, n):
            raise gexc.ServiceUnavailable("the settling reading failed")

        loop = Loop(approved(), _sent_no_answer(stored=True), record=unreadable if settling_reading_fails else None)
        request = change(loop)
        result = run(loop.submit(request))
        stored = loop.db.docs[P.request_path(loop.db.root, KEY, request["requestId"])]
        assert (result.outcome, result.detail, result.attempts, calls) == (
            "written", {"found": "its request record", "notes": "not kept"}, 1, [False]), settling_reading_fails
        assert result.answer == stored["doc"]["answer"] and loop.reads == (2 if settling_reading_fails else 1)
        monkeypatch.undo()  # the planner as it is
        again = run(loop.submit(request))
        assert (again.outcome, again.answer) == ("repeat", result.answer)


def test_an_error_of_planning_is_raised_only_when_no_commit_of_this_call_can_be_stored(monkeypatch):
    """Review F1, its bounds: nothing sent (the control), or the record found is another call's of the same request (no
    commit of this call can be applied after it): the planner's error is raised as it is, at the settling reading or at a
    later reading."""
    _planner_that_fails(monkeypatch, after=0)
    loop = Loop(approved(), committed)
    with pytest.raises(KeyError):
        run(loop.submit(change(loop)))
    monkeypatch.undo()
    for settling_reading_fails in (False, True):
        def other_call_commits_first(loop, writes, sent):
            sent.append(True)
            loop.db.commit(through_the_store(loop.db, request, now=NOW + timedelta(seconds=5)))  # same request, another call
            raise gexc.Aborted("this call's commit met the other call's record")

        def unreadable(loop, n):
            raise gexc.ServiceUnavailable("the settling reading failed")

        loop = Loop(approved(), other_call_commits_first, now=lambda: NOW + timedelta(microseconds=7),
                    record=unreadable if settling_reading_fails else None)
        request = change(loop)
        _planner_that_fails(monkeypatch, when=lambda given: given.get("repeat") is not None)
        with pytest.raises(KeyError):
            run(loop.submit(request))
        monkeypatch.undo()


def test_the_settling_reading_never_runs_past_the_requests_total_time(monkeypatch):
    """Review F4: the reading that settles a commit in doubt is given what is left of TOTAL_S, never CALL_S beyond it. A
    write that took 35 s leaves it 5 s; one that took 39.5 s leaves it 0.5 s; one that took the whole 40 s, or more,
    leaves it nothing, and it is not begun (as ``bounded`` does with no time left). On the test's own clock: the same every
    run. No operation of the request runs past TOTAL_S, and the request ends in doubt, never "not written"."""
    for write_took, settling_given in ((35.0, 5.0), (S.TOTAL_S - 0.5, 0.5), (S.TOTAL_S, None), (S.TOTAL_S + 3.0, None)):
        loop = Loop(approved(), _sent_no_answer(stored=False), draw=lambda a, b: 0.0)
        given = []

        async def on_its_clock(operation, seconds, loop=loop, given=given, write_took=write_took):
            if seconds <= 0:
                raise S.StoreTimeout("no time left")  # the real bounded: not even begun
            work = operation()
            name = work.cr_code.co_name
            given.append((name, loop.clock, seconds))
            if name == "write":  # the write transaction takes this long, then its commit goes unanswered
                loop.clock += write_took
                return await work
            if name == "read_now":  # the settling reading hangs for all the time it is given
                work.close()
                loop.clock += seconds
                raise S.StoreTimeout("no answer")
            return await work

        monkeypatch.setattr(S, "bounded", on_its_clock)
        result = run(loop.submit(change(loop)))
        settling = [(at, seconds) for name, at, seconds in given if name == "read_now"]
        assert (result.outcome, result.code, result.detail["written"]) == ("busy", "IN_DOUBT", "unknown"), write_took
        assert all(at + seconds <= S.TOTAL_S for _, at, seconds in given), given  # nothing past the request's 40 s
        assert settling == ([] if settling_given is None else [(write_took, settling_given)]), (write_took, given)
        monkeypatch.undo()


# --- step 2.6: planning off the event loop (case 19) ------------------------------------------------------------------


def where_it_runs(monkeypatch, name="plan_request"):
    """Each call of ``S.<name>``: the name of the thread it ran in, and whether an event loop runs in that thread."""
    seen, real = [], getattr(S, name)

    def spy(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            on_a_loop = True
        except RuntimeError:
            on_a_loop = False
        seen.append((threading.current_thread().name, on_a_loop))
        return real(*args, **kwargs)

    monkeypatch.setattr(S, name, spy)
    return seen


def test_every_plan_and_every_reading_for_a_page_runs_in_a_planning_thread(monkeypatch):
    """A plan (``submit``), the plan made again to settle a commit in doubt (``_settle``), and a record made for a page with
    its replay (``read_record``) run in the store's planning threads, never on the event loop; what each comes to is as
    before."""
    def other_call_commits_first(loop, writes, sent):
        sent.append(True)
        loop.db.commit(others)  # the same request, by another call (planned by the test, before the spy)
        raise gexc.Aborted("this call's commit met the other call's record")

    ticks = iter(range(1, 10_000))
    other = Loop(approved(), other_call_commits_first, now=lambda: NOW + timedelta(microseconds=next(ticks)))
    request = change(other)
    others = through_the_store(other.db, request, now=NOW + timedelta(seconds=5))
    planned = where_it_runs(monkeypatch)
    loop = Loop(approved(), committed)
    assert run(loop.submit(change(loop))).outcome == "written"
    assert run(other.submit(request)).outcome == "repeat"  # planned in submit, then again in _settle
    read = where_it_runs(monkeypatch, "record_read")
    record = run(loop.store.read_record(loop.db.root, KEY, replay=True))
    assert record.exists and record.history_errors == [] and record.seal_errors == []
    assert len(planned) == 3 and len(read) == 1, (planned, read)
    assert all(name.startswith(S.PLAN_THREAD_NAME + "_") and not on_a_loop for name, on_a_loop in planned + read), planned + read


def test_the_planning_threads_are_the_processs_own_bounded_and_named():
    threads = S.planning_threads()
    assert threads is S.planning_threads() and isinstance(threads, ThreadPoolExecutor)
    assert (threads._max_workers, threads._thread_name_prefix) == (S.PLAN_THREADS, S.PLAN_THREAD_NAME) == (2, "rc3-step3-plan")
    assert S.SLOW_PLAN_S == 1.0  # provisional, as PLAN_THREADS (decision B, T4)
    assert S.Rc3Step3Store(object())._threads() is threads
    own = ThreadPoolExecutor(max_workers=1)
    assert S.Rc3Step3Store(object(), planning=own)._threads() is own
    own.shutdown()


def test_a_plan_over_slow_plan_s_is_logged_as_a_warning_and_runs_to_its_end(monkeypatch, caplog):
    """Nothing stops a plan: one that takes longer than ``SLOW_PLAN_S`` is carried out and logged as a warning; any other is
    logged at debug, so a request keeps its one line of timing at info."""
    real = S.plan_request
    monkeypatch.setattr(S, "SLOW_PLAN_S", 0.05)
    monkeypatch.setattr(S, "plan_request", lambda *a, **k: time.sleep(0.12) or real(*a, **k))
    caplog.set_level("DEBUG", logger=S.logger.name)
    loop = Loop(approved(), committed)
    assert run(loop.submit(change(loop))).outcome == "written"  # it ran to its end, and was written
    lines = [r for r in caplog.records if "planning took" in r.getMessage()]
    assert [r.levelname for r in lines] == ["WARNING"] and "over 0.1 s, and not stopped" in lines[0].getMessage()
    assert f"in {S.PLAN_THREAD_NAME}_" in lines[0].getMessage()
    monkeypatch.setattr(S, "plan_request", real)
    caplog.clear()
    run(loop.submit(loop.db.ask("change", ops=[design("shared.skin", "흰")])))
    lines = [r for r in caplog.records if "planning took" in r.getMessage()]
    assert [r.levelname for r in lines] == ["DEBUG"] and "not stopped" not in lines[0].getMessage()
    assert [r.levelname for r in caplog.records if r.levelname != "DEBUG"] == ["INFO"]  # the request's one line


def test_a_short_plan_is_not_held_behind_a_long_one(monkeypatch):
    """Two planning threads: while one plan holds a thread, another request's plan runs in the other and is written."""
    holding, release, calls, real = threading.Event(), threading.Event(), [], S.plan_request

    def held_first(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            holding.set()
            assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(S, "plan_request", held_first)
    pool = ThreadPoolExecutor(max_workers=S.PLAN_THREADS)
    first, second = Loop(approved(), committed), Loop(approved(), committed)
    first.store._planning = second.store._planning = pool

    async def both():
        long_one = asyncio.create_task(first.submit(change(first)))
        assert await asyncio.get_running_loop().run_in_executor(None, holding.wait, 10)
        short = await asyncio.wait_for(second.submit(change(second)), 10)  # done while the first still holds its thread
        still_held = not long_one.done()
        release.set()
        return still_held, short, await long_one

    still_held, short, long_one = run(both())
    pool.shutdown()
    assert still_held and (short.outcome, long_one.outcome) == ("written", "written")


def test_a_plan_still_waiting_for_a_thread_never_begins_when_its_request_is_cancelled(monkeypatch):
    pool, release, calls = ThreadPoolExecutor(max_workers=1), threading.Event(), []
    pool.submit(release.wait, 10)  # the only planning thread is busy
    real = S.plan_request
    monkeypatch.setattr(S, "plan_request", lambda *a, **k: calls.append(True) or real(*a, **k))
    loop = Loop(approved(), committed)
    loop.store._planning = pool
    before = copy.deepcopy(loop.db.docs)

    async def cancelled():
        task = asyncio.create_task(loop.submit(change(loop)))
        for _ in range(100):  # until it has read the record and waits for a thread
            await asyncio.sleep(0.01)
            if loop.reads:
                break
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(cancelled())
    release.set()
    pool.shutdown(wait=True)
    assert loop.reads == 1 and calls == [] and loop.db.docs == before  # never planned, nothing written


async def beating_while(work, tick=0.005):
    """``work`` (a coroutine) awaited while another coroutine on the same loop asks to wake every ``tick`` seconds: what it
    came to, how long it took, and how late each wake-up was."""
    loop, late, done = asyncio.get_running_loop(), [], []

    async def beat():
        while not done:
            asked = loop.time()
            await asyncio.sleep(tick)
            late.append(loop.time() - asked - tick)

    beating = asyncio.create_task(beat())
    await asyncio.sleep(tick)
    began = time.perf_counter()
    try:
        result = await work
    finally:
        took = time.perf_counter() - began
        done.append(True)
        await beating
    return result, took, late


def _at_a_line(name):
    """A record at one of the decided lines, the change a writer of that tier asks of it (within the line, so the plan is
    made in full: two replays), and the writer."""
    if name.startswith("document"):
        limit, by = (512_000, MODEL) if "500" in name else (716_800, OWNER)
        db, ops = filled_to(limit, by)  # sized with the planner tests' shorter times: without its last two, within the line
        return db, db.ask("change", ops=ops[:-2]), by
    if name.startswith("fields"):
        fact = lambda n: suggest("behaviour.speech[+]", f"{n}")  # noqa: E731 - as step 2.5's _at_the_fields_line
        if "18" in name:
            db = Db().put(Grown(spread(1800, 10)).history)
            return db, db.ask("change", ops=[*map(fact, range(22)), op("name", display={"ko": "나린", "en": "Narin"})]), OWNER
        db = Db().put(Grown(spread(1590, 10)).edit(*(add_state(f"st_x{i}") for i in range(8)), by=MODEL).history)
        return db, db.ask("change", ops=list(map(fact, range(23)))), MODEL
    if name.startswith("entries"):
        people = "1,000" in name
        grown = Grown(person())
        grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
        grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), suggest("shared.skin", "흰"), by=MODEL).rename(995 if people else 895)
        db = Db().put(grown.history)
        return db, db.ask("change", ops=[suggest("shared.build", "큰 키")]), OWNER if people else SCRIPT
    people = "60,000" in name
    db = Db().put(long_history(250, 238 if people else 98).history)
    return db, db.ask("change", ops=[suggest("shared.outfit", "교복")]), OWNER if people else MODEL


LINES_19 = ["document 500 KB, a machine", "document 700 KB, a person", "fields 16,000, a machine", "fields 18,000, a person",
            "entries 900, a machine", "entries 1,000, a person", "work 25,000, a machine", "work 60,000, a person"]


CASE_19_WORST_S = 0.25  # the ceiling on the single latest wake-up (smoke test; set 2026-11-29, packet step note G-3)


@pytest.mark.slow
@pytest.mark.parametrize("line", LINES_19)
def test_case_19_the_loop_keeps_answering_while_a_plan_at_a_line_runs(line):
    """Case 19 in real time, a smoke test (numbers only on the backend's machine, step 2.7; these are this Mac's, not
    representative). The property itself is proven on no clock by
    ``test_case_19_on_no_clock_the_loop_has_control_at_every_await_while_a_request_is_pending``. The request is planned in
    full at the line and written, and meanwhile a coroutine on the same loop that asks to wake every 5 ms is answered all
    along. Its wake-ups (p95) are a small part of the plan's time, under the bound of step 2.6, where a plan on the loop
    (the next test) holds it for as long as the plan. Its single latest wake-up stays under ``CASE_19_WORST_S``, so a call
    that blocks the loop still fails here. The collector is off during the measured window only, so its pauses are not
    counted against the Store."""
    db, request, by = _at_a_line(line)
    loop = Loop(db, committed)
    was_on = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        result, took, late = run(beating_while(loop.submit(request, by=by)))
    finally:
        if was_on:
            gc.enable()
    assert result.outcome == "written", (line, result)
    late.sort()
    p95 = late[int(0.95 * (len(late) - 1))]
    print(f"\n[case 19] {line}: planned and written in {took:.2f} s; {len(late)} wake-ups, latest {late[-1] * 1000:.0f} ms, "
          f"p95 {p95 * 1000:.0f} ms (this Mac: not representative)")
    assert p95 < max(0.1, took / 3), (line, took, p95)  # (the document lines plan fast: bytes do not bound time)
    assert late[-1] < CASE_19_WORST_S, (line, took, late[-1])
    assert len(late) >= took / 0.05  # it kept waking throughout, not only before and after


@pytest.mark.slow
def test_case_19_the_control_a_plan_made_on_the_loop_holds_it_for_as_long():
    """The measurement above can fail: the same plan made on the event loop itself holds the coroutine's wake-up for about
    the whole plan."""
    db, request, by = _at_a_line("work 60,000, a person")

    async def on_the_loop():
        await asyncio.sleep(0)
        return through_the_store(db, request, by=by)  # planned here, on the loop, as before step 2.6

    planned, took, late = run(beating_while(on_the_loop()))
    assert planned["outcome"] == "write" and took > 0.2
    print(f"\n[case 19] control, planned on the loop in {took:.2f} s: latest wake-up {max(late) * 1000:.0f} ms late")
    assert max(late) >= 0.8 * took


class HeldThreads(Executor):
    """Planning threads the test holds (case 19, on no clock). A plan handed over is kept, not begun, until the test lets
    it go; then it runs in a thread of its own. A watchdog lets it go after ``WATCHDOG_S`` whatever happens, so a loop
    that blocks waiting for it ends the test in a failure, not a hang (the test checks who let it go)."""

    WATCHDOG_S = 5.0

    def __init__(self, on_submit=lambda: None):
        self.held, self.ran_on, self._on_submit, self._lock = [], [], on_submit, threading.Lock()

    def submit(self, fn, /, *args, **kwargs):
        self._on_submit()
        job = {"work": functools.partial(fn, *args, **kwargs), "future": Future(), "by": None}
        job["timer"] = threading.Timer(self.WATCHDOG_S, self.let_go, (job, "the watchdog"))
        job["timer"].daemon = True
        with self._lock:
            self.held.append(job)
        job["timer"].start()
        return job["future"]

    def let_go(self, job, by="the test"):
        with self._lock:
            if job["by"] is not None:
                return
            job["by"] = by
        job["timer"].cancel()

        def work():
            self.ran_on.append(threading.get_ident())
            try:
                job["future"].set_result(job["work"]())
            except BaseException as exc:  # noqa: BLE001 - handed back to the caller, as an executor does
                job["future"].set_exception(exc)

        threading.Thread(target=work, daemon=True).start()


def test_case_19_on_no_clock_the_loop_has_control_at_every_await_while_a_request_is_pending(monkeypatch):
    """Case 19, exactly (the property of step 2.6; the real-time test above is its smoke test). While one request is
    pending in the Store, a coroutine on the same loop that only yields is run between every two steps of the request:
    its read, the hand-over of its plan to the planning threads, and its write. The plan is held by the test for 100 turns
    of the loop: the request is still pending and the loop goes on answering all that time. Nothing in the Store waits
    with ``time.sleep`` on the loop's thread, and the plan runs on another thread."""
    loop_thread, blocking, real_sleep = threading.get_ident(), [], time.sleep

    def watched_sleep(seconds):
        if threading.get_ident() == loop_thread:
            blocking.append(seconds)
        real_sleep(seconds)

    monkeypatch.setattr(time, "sleep", watched_sleep)
    turns, seen = [0], []
    threads = HeldThreads(on_submit=lambda: seen.append(("plan", turns[0])))
    loop = Loop(approved(), committed)
    loop.store._planning = threads
    read, write = loop.store._snapshot, loop.store._write

    async def seen_read(*args, **kwargs):
        seen.append(("read", turns[0]))
        return await read(*args, **kwargs)

    async def seen_write(*args, **kwargs):
        seen.append(("write", turns[0]))
        return await write(*args, **kwargs)

    loop.store._snapshot, loop.store._write = seen_read, seen_write

    async def scenario():
        stop = []

        async def yielding():
            while not stop:
                turns[0] += 1
                await asyncio.sleep(0)

        ticking = asyncio.create_task(yielding())
        await asyncio.sleep(0)
        began = turns[0]
        pending = asyncio.create_task(loop.submit(change(loop)))
        for _ in range(1000):
            if threads.held:
                break
            await asyncio.sleep(0)
        assert threads.held, "the plan was never handed to the planning threads"
        held_at = turns[0]
        for _ in range(100):
            await asyncio.sleep(0)
        held = (pending.done(), turns[0] - held_at)
        threads.let_go(threads.held[0])
        result = await pending
        stop.append(True)
        await ticking
        return began, held, result, turns[0]

    began, held, result, ended = run(scenario())
    assert result.outcome == "written", result
    assert held == (False, 100)  # pending all the while, and the loop answered every turn
    assert [job["by"] for job in threads.held] == ["the test"]  # one plan, let go by the test, not by the watchdog
    assert threads.ran_on and loop_thread not in threads.ran_on
    assert blocking == []
    assert [what for what, _ in seen] == ["read", "plan", "write"]
    at = [began, *(turn for _, turn in seen), ended]
    assert all(a < b for a, b in zip(at, at[1:])), (seen, began, ended)  # the loop ran between every two steps



# --- phase-end mutation evidence: the store's own reads and writes through a client in memory, and what no test pinned --


class _Snap:
    """What the SDK's DocumentSnapshot gives the store. ``to_dict`` is None for a document that is not there, as the SDK's."""

    def __init__(self, reference, data):
        self.reference, self.id, self.exists = reference, reference.path.rsplit("/", 1)[1], data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self):
        return copy.deepcopy(self._data) if self.exists else None


class _Ref:
    def __init__(self, client, path):
        self._client, self.path = client, path

    async def get(self, *, transaction=None, timeout=None):
        self._client.gets.append((self.path, transaction, timeout))
        return _Snap(self, self._client.docs.get(self.path))

    def collection(self, name):
        return _Collection(self._client, f"{self.path}/{name}")


class _Collection:
    def __init__(self, client, path):
        self._client, self.path = client, path

    async def get(self, *, transaction=None, timeout=None):
        self._client.gets.append((self.path, transaction, timeout))
        under = [p for p in self._client.docs if p.startswith(f"{self.path}/") and "/" not in p[len(self.path) + 1:]]
        return [_Snap(_Ref(self._client, p), self._client.docs[p]) for p in sorted(under, reverse=True)]  # an order of its own


class _Transaction:
    """What the SDK's ``async_transactional`` uses of a transaction, and the creates and sets the store stages. A commit
    applies them all or none (a create of a document that is there is refused, as Firestore does)."""

    def __init__(self, client, read_only=False, max_attempts=5):
        self._client, self._read_only, self._max_attempts, self._id, self.staged = client, read_only, max_attempts, None, []

    def _clean_up(self):
        self.staged, self._id = [], None

    async def _begin(self, retry_id=None):
        self._id = b"transaction"

    async def _rollback(self):
        self._clean_up()

    def create(self, ref, data):
        self.staged.append(("create", ref.path, data))

    def set(self, ref, data):
        self.staged.append(("set", ref.path, data))

    async def _commit(self):
        assert not (self._read_only and self.staged), "a write staged in a read-only transaction"
        lost = self._client.lost.pop(0) if self.staged and self._client.lost else None
        if lost != "not applied":
            if any(op == "create" and path in self._client.docs for op, path, _ in self.staged):
                raise gexc.AlreadyExists("a document to be created is there")
            self._client.docs.update({path: copy.deepcopy(data) for _, path, data in self.staged})
        self._clean_up()
        if lost is not None:
            raise gexc.DeadlineExceeded("the answer to the commit was lost")


class Memory:
    """A Firestore client in memory for the store's own ``_snapshot``, ``_write`` and ``_read_now``, run through the SDK's
    ``async_transactional``: the documents (a ``Db``'s), every transaction asked for (its options), every read (its
    transaction and its time). ``lost``: what becomes of the next write commits ("applied" or "not applied"; no answer)."""

    def __init__(self, docs):
        self.docs, self.transactions, self.gets, self.lost = docs, [], [], []

    def document(self, path):
        return _Ref(self, path)

    def transaction(self, **options):
        self.transactions.append(options)
        return _Transaction(self, **options)


READ_ONLY, WRITE = {"read_only": True, "max_attempts": 1}, {"max_attempts": 1}


def memory_store(db):
    async def no_wait(seconds):
        pass

    if not P.from_series(db.root):  # phase 4: the project the root names is there, with no series
        db.docs.setdefault(SC.project_root(P.episode_of(db.root)), {})
    client = Memory(db.docs)
    return client, S.Rc3Step3Store(client, now=lambda: NOW, sleep=no_wait, draw=lambda a, b: 0.0, approvers=(OWNER_ID,))


def first_pin(db, by=OWNER):
    """The pin the project's first write through the store creates (phase 4)."""
    [pin] = SC.scope_writes(db.root, {}, None, by=by, at=S.server_time(lambda: NOW))
    return {pin["path"]: pin["data"]}


def test_through_its_client_the_store_reads_and_writes_exactly_what_was_planned():
    db = approved()
    client, store = memory_store(db)
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    planned = through_the_store(db, request)
    expected = {**copy.deepcopy(db.docs), **{w["path"]: copy.deepcopy(w["data"]) for w in planned["writes"]}, **first_pin(db)}
    result = run(store.submit(raw(request), root=db.root, by=OWNER))
    assert (result.outcome, result.answer, result.detail, result.attempts) == ("written", planned["answer"], {}, 1)
    assert db.docs == expected and P.versions.history_errors(db.history()) == []
    assert client.transactions == [READ_ONLY, WRITE]  # a read-only read, then one write transaction, neither retried
    assert client.gets and all(t is not None and timeout == S.CALL_S for _, t, timeout in client.gets)


def test_a_snapshot_through_its_client_is_the_record_its_request_and_what_was_there():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    client, store = memory_store(db)
    head = P.record_path(db.root, KEY)
    there = frozenset(p for p in db.docs if p == head or p.startswith(f"{head}/versions/") or p.startswith(f"{head}/decisions/"))
    asked = P.request_path(db.root, KEY, "request_000001")
    assert asked in db.docs

    async def main():
        return (await store.snapshot(db.root, KEY), await store.snapshot(db.root, KEY, "request_000001"),
                await store.snapshot(db.root, KEY, "request_absent"), await store.snapshot(db.root, "chr_9", "request_000001"),
                await store.read_record(db.root, KEY), await store.read_record(db.root, KEY, replay=True))

    plain, found, absent, missing, read, replayed = run(main())
    for snap in (plain, found, absent):
        assert snap.stored == db.read(KEY) and snap.errors == []
    assert (plain.repeat, plain.present) == (None, there)
    assert (found.repeat, found.present) == (db.docs[asked], there | {asked})
    assert (absent.repeat, absent.present) == (None, there)
    assert missing == S.Snapshot({"head": None, "versions": [], "decisions": []}, None, [], frozenset(), ({}, None))
    assert (read.exists, read.history_errors, replayed.history_errors) == (True, None, [])  # no replay unless asked
    assert client.transactions == [READ_ONLY] * 6


def test_a_commit_stored_while_its_answer_was_lost_is_settled_through_the_client_by_one_reading():
    db = approved()
    client, store = memory_store(db)
    client.lost = ["applied"]
    result = run(store.submit(raw(db.ask("change", ops=[design("shared.build", "큰 키")])), root=db.root, by=OWNER))
    assert (result.outcome, result.detail, result.attempts) == ("written", {"found": "its request record", "notes": "not kept"}, 1)
    assert client.transactions == [READ_ONLY, WRITE, READ_ONLY]  # the settling reading settles it: no reading after it
    assert P.versions.history_errors(db.history()) == []
    # not applied: the settling reading finds neither its record nor what it would create; the next attempt writes it
    db = approved()
    client, store = memory_store(db)
    client.lost = ["not applied"]
    result = run(store.submit(raw(db.ask("change", ops=[design("shared.build", "큰 키")])), root=db.root, by=OWNER))
    assert (result.outcome, result.detail, result.attempts) == ("written", {}, 2)
    assert client.transactions == [READ_ONLY, WRITE, READ_ONLY, READ_ONLY, WRITE]
    assert P.versions.history_errors(db.history()) == []


def test_a_write_transaction_through_the_client_stages_nothing_when_a_document_changed():
    db = approved()
    client, store = memory_store(db)
    planned = through_the_store(db, db.ask("change", ops=[design("shared.build", "큰 키")]))
    before = S.written_over(S.snapshot_of(*as_read(db)[1:], None), db.root, KEY)
    head = P.record_path(db.root, KEY)
    kept = copy.deepcopy(db.docs)
    db.docs[head] = {**db.docs[head], "meta": {**db.docs[head]["meta"], "work": 1}}  # another commit, after the plan
    changed = copy.deepcopy(db.docs)
    sent = []
    with pytest.raises(S._Changed) as caught:
        run(store._write(planned["writes"], before, sent))
    assert caught.value.path == head and sent == [] and db.docs == changed  # nothing staged, nothing sent
    db.docs.clear()
    db.docs.update(kept)
    run(store._write(planned["writes"], before, sent))
    assert len(sent) == 1 and db.docs == {**kept, **{w["path"]: w["data"] for w in planned["writes"]}}


def test_the_end_of_an_abandoned_operation_is_taken_whatever_it_was():
    import gc

    async def main():
        loop = asyncio.get_running_loop()
        reported = []
        loop.set_exception_handler(lambda _, context: reported.append(context["message"]))
        cancelled, failed, answered = loop.create_future(), loop.create_future(), loop.create_future()
        cancelled.cancel()
        failed.set_exception(RuntimeError("the rollback failed"))
        answered.set_result("an answer")
        for task in (cancelled, failed, answered):
            S._consume(task)  # never raises, whatever the end
        del cancelled, failed, answered, task
        gc.collect()
        return reported

    assert run(main()) == []  # the failed one's error was taken: nothing is reported as never retrieved


def test_an_operation_abandoned_at_its_time_or_cancelled_has_its_end_taken(monkeypatch):
    taken, real = [], S._consume
    monkeypatch.setattr(S, "_consume", lambda task: (taken.append(task), real(task))[1])

    async def fails_when_cancelled():
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("its rollback failed") from None

    async def main():
        with pytest.raises(S.StoreTimeout):
            await S.bounded(fails_when_cancelled, 0.01)  # it never answers: abandoned at its time
        outer = asyncio.ensure_future(S.bounded(fails_when_cancelled, 30))
        for _ in range(3):
            await asyncio.sleep(0)
        outer.cancel()  # the request is cancelled while the operation runs
        with pytest.raises(asyncio.CancelledError):
            await outer
        for _ in range(10):
            await asyncio.sleep(0)
        return [type(task.exception()).__name__ for task in taken]

    assert run(main()) == ["RuntimeError", "RuntimeError"]


def test_a_root_the_planner_refuses_is_refused_before_anything_is_read():
    loop = Loop(approved(), committed)
    result = run(loop.store.submit(raw(change(loop)), root="nowhere", by=OWNER))
    # phase 4: the root is looked at (the series gate) before the first read, so not even the snapshot is taken now
    assert (result.outcome, result.code, result.attempts, loop.reads) == ("refused", "ADDRESS", 0, 0)


def test_a_plain_refusal_is_not_logged_as_an_error(caplog):
    loop = Loop(approved(), committed)
    caplog.clear()
    result = run(loop.submit(loop.db.ask("change", ops=[design("shared.build", "큰 키")], decisions=1)))
    assert (result.outcome, result.code) == ("refused", "STALE")
    assert [r for r in caplog.records if r.levelname == "ERROR"] == []  # only a defect or a broken history is


def test_collisions_until_the_attempts_run_out_keep_what_the_last_one_said():
    def write(loop, writes, sent):
        raise S._Changed(writes[0]["path"])

    loop = Loop(approved(), write, draw=lambda a, b: 0.0)
    request = change(loop)
    first = through_the_store(loop.db, request)["writes"][0]["path"]
    result = run(loop.submit(request))
    assert (result.outcome, result.code, result.detail, result.attempts) == ("busy", "COLLIDED", {"path": first, "written": False}, 8)


def test_a_commit_in_doubt_after_the_sdks_attempts_ran_out_is_named_by_its_cause():
    exhausted = chained(ValueError(f"{S._RETRIES_EXHAUSTED}1 attempts."), cause=gexc.Aborted("x"))
    loop = Loop(approved(), sent_then(exhausted), draw=lambda a, b: 0.0)
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        "busy", "IN_DOUBT", {"written": "unknown", "commit": "Aborted", "then": "Aborted"}, 8)


def test_the_time_of_a_request_is_counted_from_its_start_on_any_clock():
    clock = [1000.0]
    store = S.Rc3Step3Store(object(), monotonic=lambda: clock[0])
    assert store._limit(1000.0) == 10.0
    clock[0] = 1035.0
    assert store._limit(1000.0) == 5.0
    tries = []

    def write(loop, writes, sent):
        tries.append(True)
        if len(tries) == 1:
            raise S._Changed(writes[0]["path"])
        committed(loop, writes, sent)

    loop = Loop(approved(), write)
    loop.clock = 1000.0  # a monotonic clock is anywhere when the request starts
    result = run(loop.submit(change(loop)))
    assert (result.outcome, result.attempts, loop.waits, loop.clock) == ("written", 2, [2.0], 1002.0)


def test_a_store_given_only_its_client_uses_the_servers_clock():
    loop = Loop(approved(), committed)
    loop.store = S.Rc3Step3Store(object())
    loop.store._snapshot, loop.store._write, loop.store._read_now = loop.snapshot, loop.write, loop.read_now
    request = change(loop)
    # phase 5: given no allowlist, a store holds the configured one, empty by default: the owner of the tests is nobody's
    assert (run(loop.submit(request)).code, loop.reads) == (S.NOT_APPROVER, 0)
    loop.store._approvers = frozenset({OWNER_ID})
    assert run(loop.submit(request)).outcome == "written"
    assert facts.is_time(_record_at(loop.db.docs[P.request_path(loop.db.root, KEY, request["requestId"])]))
    with pytest.raises(ValueError):
        S.Rc3Step3Store(None)


def test_what_is_read_and_what_is_in_doubt_cannot_be_changed_afterwards():
    import dataclasses
    empty = S.snapshot_of(None, [], [], None)
    for value, name in ((empty, "repeat"), (S.record_read(empty), "exists"), (S.Doubt("Aborted", None, frozenset()), "cause")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, name, "changed")


def test_a_result_says_nothing_it_was_not_given():
    assert S.StoreResult("busy") == S.StoreResult("busy", answer=None, code=None, detail={}, notes=[], defect=False, attempts=0)
    refused = S.result_of_refusal(P.PlanError("STALE", "x"), 0)
    assert (refused.answer, refused.attempts) == (None, 0)


def test_the_stores_codes_and_its_defects_read_as_the_planners_refusals():
    assert (S.NOT_IN_PHASE, S.STORE_WRITES, S.STORE_SHAPE, S.COLLIDED, S.FIRESTORE_REFUSED, S.IN_DOUBT) == (
        "NOT_IN_PHASE", "STORE_WRITES", "STORE_SHAPE", "COLLIDED", "FIRESTORE_REFUSED", "IN_DOUBT")
    err = S.StoreDefect("STORE_SHAPE", "a value Firestore would refuse", where="doc.n")
    assert (err.code, err.detail) == ("STORE_SHAPE", {"where": "doc.n"})
    assert str(err) == str(P.PlanError("STORE_SHAPE", "a value Firestore would refuse")) == "STORE_SHAPE: a value Firestore would refuse"


def test_what_is_wrong_with_a_plans_writes_is_said_exactly():
    db, request, planned = planned_change()
    writes = planned["writes"]
    n, head = len(writes), P.record_path(db.root, KEY)
    h = next(i for i, w in enumerate(writes) if w["path"] == head)
    d = next(i for i, w in enumerate(writes) if "/decisions/" in w["path"])
    a = next(i for i, w in enumerate(writes) if "/requests/" in w["path"])
    at = lambda i, **given: [{**w, **given} if j == i else w for j, w in enumerate(writes)]  # noqa: E731
    without = lambda i: [w for j, w in enumerate(writes) if j != i]  # noqa: E731
    cases = {
        "nothing": ([], ["a plan writes its record's documents"]),
        "no list": ({"writes": writes}, ["a plan writes its record's documents"]),
        "not a write": ([*writes, "x"], [f"writes[{n}]: not a write"]),
        "a write with more": ([*writes, {**writes[h], "merge": True}], [f"writes[{n}]: not a write"]),
        "elsewhere": ([*writes, {"op": "set", "path": "projects/p1/chapter/data", "data": {}}],
                      [f"writes[{n}]: not one of this record's documents"]),
        "no path": ([*writes, {"op": "set", "path": None, "data": {}}], [f"writes[{n}]: not one of this record's documents"]),
        "an update": (at(h, op="update"), [f"writes[{h}]: 'update' is neither a create nor a set"]),
        "written twice": ([*writes, copy.deepcopy(writes[h])], [f"writes[{n}]: {head} is written twice"]),
        "an entry written over": (at(d, op="set"), [f"writes[{d}]: {writes[d]['path']} is created, never written over"]),
        "a request written over": (at(a, op="set"), [f"writes[{a}]: {writes[a]['path']} is created, never written over",
                                                     "the request is recorded with what it wrote"]),
        "not the store's form": (at(h, data=writes[h]["data"]["doc"]), [f"writes[{h}]: not in the store's form"]),
        "a nested array": (at(h, data=P.wrap({"x": [[1]]})), [f"writes[{h}].doc.x[0]: an array directly inside an array"]),
        "no head": (without(h), ["the record's head is not written"]),
        "no entry": (without(d), ["a plan adds one entry to the log"]),
        "two entries": ([*writes, {**writes[d], "path": P.decision_path(db.root, KEY, 99)}], ["a plan adds one entry to the log"]),
        "no request record": (without(a), ["the request is recorded with what it wrote", "a plan records one request"]),
        "two requests": ([*writes, {**writes[a], "path": P.request_path(db.root, KEY, "request_two_")}], ["a plan records one request"]),
    }
    for name, (ws, errors) in cases.items():
        assert S.write_errors(ws, root=db.root, key=KEY, request_id=request["requestId"]) == errors, name


def test_what_firestore_would_refuse_is_said_exactly_and_where():
    cases = {
        "a name that is no word": ({"doc": {1: 1}}, ["doc: a field name is a word"]),
        "a reserved name": ({"doc": {"a": {"__x__": 1}}}, ["doc.a: a field name of the form __…__"]),
        "a reserved name, at the top": ({"__doc__": {}}, ["a field name of the form __…__"]),
        "a name with a surrogate": ({"doc": {"\udc00": 1}}, ["doc: a field name is UTF-8"]),
        "a name too long": ({"doc": {"x" * 1501: 1}}, ["doc: a field name of 1501 bytes"]),
        "beyond 64 bits": ({"doc": {"n": 2**63}}, ["doc.n: an integer beyond 64 bits"]),
        "not a number": ({"doc": {"n": math.nan}}, ["doc.n: a number JSON cannot hold"]),
        "bytes": ({"doc": {"b": b"x"}}, ["doc.b: a bytes, which the store does not write"]),
        "a lone surrogate": ({"doc": {"s": "\ud800"}}, ["doc.s: a text that is not UTF-8"]),
        "an array in an array, deeper": ({"doc": {"a": [{"b": [1, [2]]}]}}, ["doc.a[0].b[1]: an array directly inside an array"]),
        "an array at the top": ({"a": [1, {"b": 2}]}, []),
        "an array in an array at the top": ({"a": [[1]]}, ["a[0]: an array directly inside an array"]),
    }
    for name, (data, errors) in cases.items():
        assert S.firestore_value_errors(data) == errors, name


def test_once_twenty_errors_are_found_nothing_more_is_looked_at():
    looked = []

    class Watched(str):
        def encode(self, *args, **kwargs):
            looked.append(True)
            return str.encode(self, *args, **kwargs)

    assert S.firestore_value_errors({"doc": {"z": Watched("v")}}) == [] and looked == [True]  # a text is looked at
    looked.clear()
    many = {"doc": {**{f"k{i}": [[1]] for i in range(S._MOST_ERRORS)}, "z": Watched("v")}}
    assert len(S.firestore_value_errors(many)) == S._MOST_ERRORS and looked == []


def test_what_a_document_at_the_wrong_address_holds_is_said_exactly():
    db = approved()
    _, head, versions_read, decisions_read = as_read(db)
    for item, error in ((("000097", "x"), "decisions/000097: holds n None"),
                        (("000098", {"doc": {}, "meta": {"rules": 1}}), "decisions/000098: holds n None"),
                        (("000096", {"doc": {"n": "000096"}, "meta": {"rules": 1}}), "decisions/000096: holds n str"),
                        (("000095", {"doc": {"n": 95.0}, "meta": {"rules": 1}}), "decisions/000095: holds n 95.0"),
                        (("000001", {"doc": {"n": True}, "meta": {"rules": 1}}), "decisions/000001: holds n True")):
        assert S.snapshot_of(head, versions_read, [*decisions_read, item], None).errors == [error], item


def test_same_answers_true_or_false():
    assert S.same(1, 1.0) is False and S.same({"a": 1}, {"b": 1}) is False and S.same([1], [1, 2]) is False
    assert S.same({"a": [1]}, {"a": [1]}) is True


def test_an_unreadable_record_is_not_said_to_be_newer_and_is_not_replayed():
    db = approved()
    _, head, versions_read, decisions_read = as_read(db)
    for bad in ({"doc": head["doc"]}, {**head, "updatedAt": 1}):
        for replay in (False, True):
            read = S.record_read(S.snapshot_of(bad, versions_read, decisions_read, None), replay=replay)
            assert (read.exists, read.history, read.newer_rules, read.seal_errors, read.history_errors) == (True, None, False, [], None)


def test_firestores_refusal_is_named_with_its_message_cut_short():
    refused = S.result_of_ending(gexc.InvalidArgument("too big"), 1)
    assert refused.detail == {"error": "InvalidArgument", "message": "400 too big"}
    long = S.result_of_ending(gexc.PermissionDenied("x" * 600), 1)
    assert long.detail == {"error": "PermissionDenied", "message": str(gexc.PermissionDenied("x" * 600))[:500]}
    assert len(long.detail["message"]) == 500


def test_a_wait_is_never_longer_than_the_time_left_even_under_a_second():
    assert S.wait_before(2, 0.5, lambda a, b: b) == 0.5 and S.wait_before(2, 1.0, lambda a, b: b) == 1.0

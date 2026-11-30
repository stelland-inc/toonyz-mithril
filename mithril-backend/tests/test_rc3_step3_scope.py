"""Step 3 M1-6 phase 4 (A-07, Q13): where a project's records live, the closed series gate, and the scope pin.

The pure rules (``rc3_step3_scope``), then the store's use of them on the in-memory fakes of the store's own tests. The
emulator tests are in ``test_rc3_step3_store_emulator.py``.
"""
from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest

from app.core import rc3_step3_scope as SC
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store import NOW, Loop, committed, memory_store, raw, run
from tests.test_rc3_step3_store_plan import KEY, MODEL, OWNER, Db, approved, design, made, person

AT = S.server_time(lambda: NOW)
PIN = "projects/p1/rc3Step3/scope"


def code_of(call, *args, **kwargs):
    with pytest.raises(P.PlanError) as caught:
        call(*args, **kwargs)
    return caught.value.code


# --- the scope rule (Q13 D) ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("project", [{}, {"seriesId": None}, {"seriesId": ""}, {"name": "x", "ownerId": "u1"}])
def test_a_project_without_a_series_keeps_its_records_under_itself(project):
    assert SC.root_of("p1", project) == "projects/p1"


def test_a_project_that_names_a_series_would_keep_them_under_the_series():
    assert SC.root_of("p1", {"seriesId": "s_1"}) == "series/s_1"


@pytest.mark.parametrize("series", [7, True, ["s1"], {"id": "s1"}, "a/b", "__s__", " s1", "s" * 129, "시리즈"])
def test_a_series_named_in_a_form_that_is_no_id_is_refused(series):
    assert code_of(SC.root_of, "p1", {"seriesId": series}) == SC.SERIES_ID


@pytest.mark.parametrize("project", [None, [], "p1", 0])
def test_a_project_that_is_not_there_is_refused(project):
    assert code_of(SC.root_of, "p1", project) == SC.NO_PROJECT


@pytest.mark.parametrize("project_id", ["", "a/b", "__p__", 7, None, "p" * 129])
def test_a_project_id_is_a_document_id(project_id):
    for call in (SC.project_root, SC.pin_path):
        assert code_of(call, project_id) == "ADDRESS"
    assert code_of(SC.root_of, project_id, {}) == "ADDRESS"


# --- the series gate (Q13 condition 4) -------------------------------------------------------------------------------


def test_the_series_gate_is_closed_and_is_a_constant():
    assert SC.SERIES_GATE_OPEN is False
    assert code_of(SC.require_open, "series/s1") == SC.SERIES_GATE_CLOSED
    assert SC.require_open("projects/p1") is None
    assert code_of(SC.require_open, "nowhere") == "ADDRESS"


def test_no_setting_and_no_argument_opens_the_gate():
    source = Path(SC.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported == {"__future__", "typing", "app.core"} and "settings" not in source.replace("setting, argument", "")
    # assigned once, to False, at the module's top; nothing else in the module writes it
    assigned = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "SERIES_GATE_OPEN" for t in n.targets)]
    assert len(assigned) == 1 and assigned[0] in tree.body and isinstance(assigned[0].value, ast.Constant)
    assert assigned[0].value.value is False


def test_a_series_root_names_no_project_and_a_project_root_its_project():
    assert code_of(SC.project_of, "series/s1") == SC.SERIES_GATE_CLOSED
    assert SC.project_of("projects/p1") == "p1"


def test_with_the_gate_open_a_series_root_still_names_no_single_project(monkeypatch):
    monkeypatch.setattr(SC, "SERIES_GATE_OPEN", True)
    assert code_of(SC.project_of, "series/s1") == SC.SERIES_GATE_CLOSED


# --- the pin --------------------------------------------------------------------------------------------------------


def test_the_pin_is_the_stores_document_of_who_wrote_first_and_where():
    assert SC.pin_path("p1") == PIN
    assert SC.pin_doc("projects/p1", "p1", by=MODEL, at=AT) == {
        "doc": {"schema": "rc3Step3Scope/1", "projectId": "p1", "root": "projects/p1", "by": MODEL, "at": AT},
        "meta": {"rules": P.RULES}}


@pytest.mark.parametrize(("by", "at"), [("someone", AT), ("", AT), (OWNER, "yesterday"), (OWNER, "2026-11-30T00:00:00")])
def test_a_pin_names_a_writer_and_a_time(by, at):
    assert code_of(SC.pin_doc, "projects/p1", "p1", by=by, at=at) == "WRITER"


def _pin(**doc):
    return {"doc": {"schema": "rc3Step3Scope/1", "projectId": "p1", "root": "projects/p1", "by": OWNER, "at": AT, **doc},
            "meta": {"rules": 1}}


def test_a_stored_pin_says_its_root():
    assert SC.pinned("p1", _pin()) == "projects/p1"


@pytest.mark.parametrize("stored", [
    None, {}, [], {"doc": _pin()["doc"]}, {**_pin(), "extra": 1}, _pin(schema="rc3Step3Scope/2"), _pin(projectId="p2"),
    _pin(root=None), _pin(root=["projects/p1"]), {"doc": {**_pin()["doc"], "more": 1}, "meta": {}},
    {"doc": {k: v for k, v in _pin()["doc"].items() if k != "by"}, "meta": {}}, {"doc": "projects/p1", "meta": {}},
])
def test_a_pin_the_store_did_not_write_is_refused(stored):
    assert code_of(SC.pinned, "p1", stored) == SC.PIN_STORED


def test_the_first_write_creates_the_pin_and_every_later_one_adds_nothing():
    [first] = SC.scope_writes("projects/p1", {}, None, by=OWNER, at=AT)
    assert first == {"op": "create", "path": PIN, "data": SC.pin_doc("projects/p1", "p1", by=OWNER, at=AT)}
    assert SC.scope_writes("projects/p1", {}, first["data"], by=MODEL, at=AT) == []
    assert SC.scope_of("projects/p1", {}, first["data"]) == "p1" and SC.scope_of("projects/p1", {}, None) is None


def test_a_pin_of_another_root_is_refused():
    other = _pin(root="projects/p9")
    assert code_of(SC.scope_of, "projects/p1", {}, other) == SC.SCOPE_MOVED
    assert code_of(SC.scope_writes, "projects/p1", {}, other, by=OWNER, at=AT) == SC.SCOPE_MOVED


def test_a_project_that_joined_a_series_has_no_root_while_the_gate_is_closed():
    for pin in (None, _pin()):
        assert code_of(SC.scope_of, "projects/p1", {"seriesId": "s1"}, pin) == SC.SERIES_GATE_CLOSED


def test_with_the_gate_open_a_project_that_joined_a_series_is_moved_never_followed(monkeypatch):
    monkeypatch.setattr(SC, "SERIES_GATE_OPEN", True)
    assert code_of(SC.scope_of, "projects/p1", {"seriesId": "s1"}, _pin()) == SC.SCOPE_MOVED


def test_the_project_must_be_there_whatever_its_pin_says():
    assert code_of(SC.scope_of, "projects/p1", None, _pin()) == SC.NO_PROJECT


# --- through the store ------------------------------------------------------------------------------------------------


def _created(loop):
    request = loop.db.ask("change", ops=[design("shared.build", "큰 키")])
    return run(loop.submit(request))


def test_the_projects_first_write_creates_its_pin_in_the_same_transaction():
    staged = []

    def write(loop, writes, sent):
        staged.append([w["path"] for w in writes])
        committed(loop, writes, sent)

    loop = Loop(approved(), write)
    result = _created(loop)
    assert result.outcome == S.WRITTEN and PIN in staged[0]
    assert loop.db.docs[PIN] == SC.pin_doc("projects/p1", "p1", by=OWNER, at=AT)
    again = run(loop.submit(loop.db.ask("change", ops=[design("shared.skin", "흰")])))
    assert again.outcome == S.WRITTEN and all(PIN not in paths for paths in staged[1:])
    assert loop.db.docs[PIN] == SC.pin_doc("projects/p1", "p1", by=OWNER, at=AT)  # never written again


def test_a_record_created_first_pins_the_project_with_its_writer():
    db = Db()
    loop = Loop(db, committed)
    result = run(loop.submit(db.ask("create", content=person()), by=MODEL))
    assert result.outcome == S.WRITTEN and loop.db.docs[PIN]["doc"]["by"] == MODEL


def test_a_refused_request_writes_no_pin():
    loop = Loop(approved(), committed)
    result = run(loop.submit(loop.db.ask("change", ops=[design("shared.build", "큰 키")], decisions=1)))
    assert (result.outcome, result.code) == (S.REFUSED, "STALE") and PIN not in loop.db.docs


def test_a_series_root_is_refused_before_anything_is_read():
    loop = Loop(approved(), committed)
    result = run(loop.store.submit(raw(loop.db.ask("change", ops=[design("shared.build", "큰 키")])), root="series/s1",
                                   by=OWNER))
    assert (result.outcome, result.code, result.attempts, loop.reads) == (S.REFUSED, SC.SERIES_GATE_CLOSED, 0, 0)


@pytest.mark.parametrize(("project", "pin", "code"), [
    ({"seriesId": "s1"}, None, SC.SERIES_GATE_CLOSED),
    ({"seriesId": "s1"}, "ours", SC.SERIES_GATE_CLOSED),
    ({"seriesId": 3}, None, SC.SERIES_ID),
    (None, None, SC.NO_PROJECT),
    ({}, "another root", SC.SCOPE_MOVED),
    ({}, "not a pin", SC.PIN_STORED),
])
def test_a_project_whose_records_cannot_live_here_is_refused_and_nothing_is_written(project, pin, code):
    db = approved()
    if pin is not None:
        db.docs[PIN] = {"ours": _pin(), "another root": _pin(root="projects/p9"), "not a pin": {"doc": {}, "meta": {}}}[pin]
    loop = Loop(db, committed)
    loop.project = project
    before = copy.deepcopy(loop.db.docs)
    result = run(loop.submit(loop.db.ask("change", ops=[design("shared.build", "큰 키")])))
    assert (result.outcome, result.code, result.attempts) == (S.REFUSED, code, 0)
    assert loop.db.docs == before


def test_a_snapshot_that_did_not_read_the_scope_is_a_defect():
    loop = Loop(approved(), committed)

    async def no_scope(root, key, request_id=None):
        return S.snapshot_of(None, [], [], None)

    loop.store._snapshot = no_scope
    result = run(loop.submit(loop.db.ask("create", content=person())))
    assert (result.outcome, result.code, result.defect) == (S.REFUSED, S.STORE_SCOPE, True)


def test_a_record_is_read_for_a_page_only_where_its_project_keeps_it():
    db = made()
    client, store = memory_store(db)
    assert run(store.read_record(db.root, KEY)).exists
    assert code_of(run, store.read_record("series/s1", KEY)) == SC.SERIES_GATE_CLOSED
    client.docs["projects/p1"] = {"seriesId": "s1"}
    assert code_of(run, store.read_record(db.root, KEY)) == SC.SERIES_GATE_CLOSED
    client.docs["projects/p1"] = {}
    client.docs[PIN] = _pin(root="projects/p9")
    assert code_of(run, store.read_record(db.root, KEY)) == SC.SCOPE_MOVED
    del client.docs["projects/p1"]
    assert code_of(run, store.read_record(db.root, KEY)) == SC.NO_PROJECT


def test_through_its_client_the_snapshot_reads_the_project_and_its_pin_in_its_one_read_only_transaction():
    db = made()
    client, store = memory_store(db)
    snap = run(store.snapshot(db.root, KEY))
    assert snap.scope == ({}, None) and PIN not in snap.present
    run(store.submit(raw(db.ask("change", ops=[design("shared.build", "큰 키")])), root=db.root, by=OWNER))
    snap = run(store.snapshot(db.root, KEY))
    assert snap.scope == ({}, client.docs[PIN]) and PIN in snap.present
    read_only = [t for t in client.transactions if t.get("read_only")]
    assert len(read_only) == 3 and client.transactions.count({"max_attempts": 1}) == 1


def test_a_series_snapshot_reads_no_project():
    db = Db(root="series/s1")
    client, store = memory_store(db)
    assert run(store.snapshot(db.root, KEY)).scope is None


# --- the phase-end undo of this module: what each surviving mutant showed untested (X-F packet §4.5) ------------------


def test_the_codes_a_route_reads_are_fixed():
    assert (SC.SERIES_GATE_CLOSED, SC.NO_PROJECT, SC.SERIES_ID, SC.SCOPE_MOVED, SC.PIN_STORED) == (
        "SERIES_GATE_CLOSED", "NO_PROJECT", "SERIES_ID", "SCOPE_MOVED", "PIN_STORED")
    assert (SC.SCOPE_SCHEMA, SC.SCOPE_COLLECTION, SC.SCOPE_DOC) == ("rc3Step3Scope/1", "rc3Step3", "scope")


def test_a_project_id_that_is_none_is_refused_by_name():
    with pytest.raises(P.PlanError) as caught:
        SC.project_root("p/1")
    assert (caught.value.code, caught.value.detail) == ("ADDRESS", {"what": "project"})

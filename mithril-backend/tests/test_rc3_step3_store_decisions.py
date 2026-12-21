"""Step 3 M1-6 phase 5 (A-08): approve, discard and confirm through the store, under the approver rule (D6, option (b)).

The shared guard (``rc3_step3_approvers``: the allowlist, the session reference, the marks), then the store on the in-memory
fakes of its own tests. Who decides is only ever the server's word: ``by``, the allowlist and the session reference are
the caller's, never the request's.
"""
from __future__ import annotations

import copy
import hashlib
import hmac

import pytest

from app.config import Settings
from app.core import rc3_step3_approvers as A
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store import Loop, committed, raw, run
from tests.test_rc3_step3_store_plan import (
    CHOOSE,
    KEY,
    MODEL,
    OTHER,
    OWNER,
    OWNER_ID,
    READ,
    SCRIPT,
    Db,
    Grown,
    approved,
    design,
    person,
    state,
    suggest,
)

REF = "k1:" + "ab" * 32
SESSION = "Jx81aQ0oNHfMxVb2wRtz"  # a mithrilSessions document ID has this form


# --- the allowlist ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("raw_value", "ids"), [
    ("", set()), (" ", set()), ("u1", {"u1"}), ("u1, u2", {"u1", "u2"}), (",u1,,", {"u1"}), (" u1 ,u1", {"u1"}),
    ("u1;u2", set()), ("owner:u1", set()), ("u 1", set()), ("*", set()), ("u1,*", {"u1"}), ("유저", set()),
    ("x" * 128, {"x" * 128}), ("x" * 129, set()), (None, set()), (["u1"], set()), (1, set()),
])
def test_a_configured_allowlist_names_only_well_formed_ids_and_never_more(raw_value, ids):
    assert A.allowlist(raw_value) == frozenset(ids)


def test_the_settings_default_to_nobody_and_no_key():
    settings = Settings(_env_file=None)
    assert (settings.rc3_step3_approver_uids, settings.rc3_step3_session_ref_key, settings.rc3_step3_session_ref_key_id) == (
        "", "", "k1")


def test_the_configured_allowlist_is_the_servers(monkeypatch):
    import app.config as config

    monkeypatch.setattr(config, "get_settings", lambda: Settings(_env_file=None, rc3_step3_approver_uids="u1, u9"))
    assert A.configured() == frozenset({"u1", "u9"})
    monkeypatch.setattr(config, "get_settings", lambda: Settings(_env_file=None))
    assert A.configured() == frozenset()


@pytest.mark.parametrize(("by", "person", "approver", "refused"), [
    (OWNER, OWNER_ID, OWNER_ID, False), (OTHER, "u2", None, True), (MODEL, None, None, False), (SCRIPT, None, None, False),
    (READ, None, None, False), ("owner:", None, None, False), ("admin:u1", None, None, False), ("", None, None, False),
    (None, None, None, False), ("owner:u1:x", "u1:x", None, True),
])
def test_who_is_a_person_and_who_decides(by, person, approver, refused):
    allowed = frozenset({OWNER_ID})
    assert (A.person_of(by), A.approver_id(by, allowed), A.is_refused_person(by, allowed)) == (person, approver, refused)


def test_with_an_empty_allowlist_nobody_decides_and_every_person_is_refused():
    assert A.approver_id(OWNER, frozenset()) is None and A.is_refused_person(OWNER, frozenset())
    assert not A.is_refused_person(MODEL, frozenset())


# --- the session reference (AR-b) -------------------------------------------------------------------------------------


def test_the_session_reference_is_a_keyed_hash_with_its_key_id():
    key = b"k" * 32
    ref = A.session_reference(SESSION, key=key, key_id="k2")
    assert ref == "k2:" + hmac.new(key, SESSION.encode(), hashlib.sha256).hexdigest()
    assert SESSION not in ref and A.is_reference(ref)
    assert A.session_reference(SESSION, key=key, key_id="k2") == ref  # one session, one reference: audit correlation
    assert A.session_reference(SESSION + "x", key=key, key_id="k2") != ref
    assert A.session_reference(SESSION, key=b"j" * 32, key_id="k2") != ref  # another key: another reference


@pytest.mark.parametrize(("session_id", "key", "key_id"), [
    ("", b"k" * 32, "k1"), (None, b"k" * 32, "k1"), (SESSION, b"k" * 31, "k1"), (SESSION, "k" * 32, "k1"),
    (SESSION, b"k" * 32, ""), (SESSION, b"k" * 32, "k:1"), (SESSION, b"k" * 32, "k" * 33),
])
def test_a_reference_needs_a_session_a_secret_and_a_key_id(session_id, key, key_id):
    with pytest.raises(ValueError):
        A.session_reference(session_id, key=key, key_id=key_id)


def test_the_configured_reference_needs_a_configured_key(monkeypatch):
    import app.config as config

    monkeypatch.setattr(config, "get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(ValueError):
        A.configured_reference(SESSION)
    monkeypatch.setattr(config, "get_settings", lambda: Settings(
        _env_file=None, rc3_step3_session_ref_key="s" * 40, rc3_step3_session_ref_key_id="k7"))
    assert A.configured_reference(SESSION) == A.session_reference(SESSION, key=b"s" * 40, key_id="k7")


@pytest.mark.parametrize("value", [
    SESSION, "", None, 7, "k1:" + "AB" * 32, "k1:" + "ab" * 31, "k1:" + "ab" * 33, ":" + "ab" * 32, "k1" + "ab" * 32,
    "k 1:" + "ab" * 32, "k1:" + "ab" * 32 + "\n", "k" * 33 + ":" + "ab" * 32,
])
def test_only_a_reference_has_the_form_of_one(value):
    assert not A.is_reference(value)
    with pytest.raises(ValueError):
        A.marks(value)


def test_the_marks_of_a_decision():
    assert A.marks(REF) == {"identity": "unverified", "session": REF} and A.IDENTITY == "unverified"


# --- through the store ------------------------------------------------------------------------------------------------


def decide(loop, kind, *, by=OWNER, session_ref=REF, **given):
    return run(loop.store.submit(raw(loop.db.ask(kind, **given)), root=loop.db.root, by=by, session_ref=session_ref))


def pending():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    return db


def decision_doc(db, number):
    return db.docs[P.decision_path(db.root, KEY, number)]


def test_an_approver_approves_and_the_entry_carries_its_marks_beside_m1_3s_document():
    loop = Loop(pending(), committed)
    before = {path: copy.deepcopy(doc) for path, doc in loop.db.docs.items()}
    result = decide(loop, "approve")
    assert (result.outcome, result.answer["kind"], result.answer["approvedVersion"]) == (S.WRITTEN, "approve", 2)
    entry = decision_doc(loop.db, result.answer["decisions"])
    assert entry["meta"]["identity"] == "unverified" and entry["meta"]["session"] == REF
    assert set(entry["doc"]) == set(decision_doc(loop.db, 1)["doc"])  # M1-3's document, not one field more
    assert entry["doc"]["by"] == OWNER
    # the decided version 1 and every earlier entry stand as they were (the pending version 2 is decided: set once)
    kept = {p: d for p, d in before.items() if "/decisions/" in p or p.endswith("/versions/000001")}
    assert {p: loop.db.docs[p] for p in kept} == kept
    assert P.versions.history_errors(loop.db.history()) == []


def test_an_approver_discards_with_the_same_marks():
    loop = Loop(pending(), committed)
    result = decide(loop, "discard")
    assert (result.outcome, result.answer["pendingVersion"]) == (S.WRITTEN, None)
    meta = decision_doc(loop.db, result.answer["decisions"])["meta"]
    assert (meta["identity"], meta["session"]) == ("unverified", REF)


def test_a_change_carries_no_marks_whoever_asks():
    loop = Loop(approved(), committed)
    for by, value in ((OWNER, design("shared.skin", "흰")), (MODEL, suggest("shared.face", "둥근"))):
        result = run(loop.submit(loop.db.ask("change", ops=[value]), by=by))
        assert result.outcome == S.WRITTEN
        assert set(decision_doc(loop.db, result.answer["decisions"])["meta"]) == {"rules", "work"}


@pytest.mark.parametrize("kind", ["approve", "discard"])
@pytest.mark.parametrize("session_ref", [None, "", SESSION, "k1:" + "AB" * 32, {"ref": REF}])
def test_a_decision_without_a_session_reference_is_refused_before_anything_is_read(kind, session_ref):
    loop = Loop(pending(), committed)
    result = decide(loop, kind, session_ref=session_ref)
    assert (result.outcome, result.code, result.attempts, loop.reads) == (S.REFUSED, S.SESSION_REF, 0, 0)


@pytest.mark.parametrize("by", [MODEL, SCRIPT, READ])
@pytest.mark.parametrize("kind", ["approve", "discard"])
def test_a_machine_never_decides(by, kind):
    loop = Loop(pending(), committed)
    result = decide(loop, kind, by=by)
    assert (result.outcome, result.code, loop.reads) == (S.REFUSED, S.NOT_APPROVER, 0)


@pytest.mark.parametrize(("kind", "given"), [
    ("create", {"content": person("chr_2"), "key": "chr_2"}), ("change", {"ops": [design("shared.skin", "흰")]}),
    ("approve", {}), ("discard", {}),
])
def test_a_person_not_on_the_allowlist_is_refused_for_every_request_before_anything_is_read(kind, given):
    loop = Loop(pending(), committed)
    before = copy.deepcopy(loop.db.docs)
    result = decide(loop, kind, by=OTHER, **given)
    assert (result.outcome, result.code, result.attempts, loop.reads) == (S.REFUSED, S.NOT_APPROVER, 0, 0)
    assert loop.db.docs == before


def test_with_an_empty_allowlist_nothing_is_approved_and_machines_still_suggest():
    loop = Loop(pending(), committed)
    loop.store._approvers = frozenset()
    assert decide(loop, "approve").code == S.NOT_APPROVER
    assert run(loop.submit(loop.db.ask("change", ops=[design("shared.skin", "흰")]))).code == S.NOT_APPROVER
    assert run(loop.submit(loop.db.ask("change", ops=[suggest("shared.skin", "흰")]), by=MODEL)).outcome == S.WRITTEN


def test_an_owner_the_request_names_is_never_taken():
    loop = Loop(pending(), committed)
    for claim in ({"owner_id": OWNER_ID}, {"by": OWNER}, {"session": REF}, {"approver": OWNER_ID}, {"identity": "verified"}):
        result = run(loop.store.submit(raw({**loop.db.ask("approve"), **claim}), root=loop.db.root, by=MODEL, session_ref=REF))
        assert (result.outcome, result.code) == (S.REFUSED, "REQUEST"), claim


def test_the_allowlist_is_given_as_ids_never_as_a_string_or_a_wrong_form():
    for given in ("u1", ["owner:u1"], ["u 1"], [1], [""]):
        with pytest.raises(ValueError):
            S.Rc3Step3Store(object(), approvers=given)
    assert S.Rc3Step3Store(object(), approvers=["u1", "u2"])._approvers == frozenset({"u1", "u2"})


def test_an_approved_version_never_changes():
    loop = Loop(pending(), committed)
    assert decide(loop, "approve").outcome == S.WRITTEN
    approved_at = P.version_path(loop.db.root, KEY, 2)
    kept = copy.deepcopy(loop.db.docs[approved_at])
    result = run(loop.submit(loop.db.ask("change", ops=[design("shared.skin", "흰")])))
    assert (result.outcome, result.answer["approvedVersion"], result.answer["pendingVersion"]) == (S.WRITTEN, 2, 3)
    assert decide(loop, "discard").outcome == S.WRITTEN
    assert loop.db.docs[approved_at] == kept  # a change makes a pending version, a discard drops it: version 2 stands
    again = decide(loop, "approve", version=2)
    assert again.outcome == S.REFUSED and loop.db.docs[approved_at] == kept


def test_a_repeated_decision_is_answered_from_its_record_whatever_session_sends_it_again():
    loop = Loop(pending(), committed)
    request = loop.db.ask("approve")
    first = run(loop.store.submit(raw(request), root=loop.db.root, by=OWNER, session_ref=REF))
    again = run(loop.store.submit(raw(request), root=loop.db.root, by=OWNER, session_ref="k1:" + "cd" * 32))
    assert (first.outcome, again.outcome, again.answer) == (S.WRITTEN, S.REPEAT, first.answer)


def test_a_trusted_owner_settles_a_conflict_beyond_the_entries_line_through_the_store():
    """Decision A, reachable through the store from phase 5 on: the allowlisted owner's settle past the 1,000 entries."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL).rename(996)
    loop = Loop(Db().put(grown.history), committed)
    result = run(loop.submit(loop.db.ask("change", ops=CHOOSE)))
    assert result.outcome == S.WRITTEN
    assert [(n["code"], n["rule"]) for n in result.notes if n["code"] == "SETTLED_BEYOND"] == [("SETTLED_BEYOND", "ENTRIES")]
    machine = Loop(Db().put(grown.history), committed)
    assert run(machine.submit(machine.db.ask("change", ops=CHOOSE), by=MODEL)).code == "ENTRIES"


def test_an_approver_decides_on_a_record_at_its_lines():
    """Machine-write review (a), condition 4: approve and discard stay available on a full record."""
    db = Db().put(Grown().approve().rename(997).history)
    db.change(design("shared.build", "큰 키"))  # the 1,000th entry: a pending version
    assert db.history()["head"]["decisions"] == 1000
    loop = Loop(db, committed)
    assert run(loop.submit(loop.db.ask("change", ops=[design("shared.skin", "흰")]))).code == "ENTRIES"
    assert decide(loop, "approve").outcome == S.WRITTEN


def test_a_confirmation_is_planned_for_the_projects_own_episode_and_stays_closed():
    """Phase 5 wires confirm, but every confirmation is of a series record, and a series' records are out of reach."""
    loop = Loop(approved(), committed)
    confirm = {"requestId": "request_999999", "kind": "confirm", "recordKey": KEY, "reason": "r", "version": 1,
               "confirmations": 0}
    result = run(loop.store.submit(raw(confirm), root=loop.db.root, by=OWNER, session_ref=REF))
    assert (result.outcome, result.code) == (S.REFUSED, "NOT_A_SERIES")
    result = run(loop.store.submit(raw(confirm), root="series/s1", by=OWNER, session_ref=REF))
    assert (result.outcome, result.code, loop.reads) == (S.REFUSED, "SERIES_GATE_CLOSED", 1)
    given = S.planner_inputs(root="projects/p1", by=OWNER, at="x", stored={}, repeat=None, kind="confirm")
    assert (given["episode_root"], given["episode"]) == ("projects/p1", "p1")
    assert S.planner_inputs(root="projects/p1", by=OWNER, at="x", stored={}, repeat=None, kind="approve")["episode"] is None


def test_the_planner_refuses_marks_on_anything_but_a_decision():
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    with pytest.raises(P.PlanError) as caught:
        P.plan(request, root=db.root, stored=db.read(), by=OWNER, at=S.server_time(), owner_id=OWNER_ID, links=[],
               texts=None, episode_root=None, episode=None, repeat=None, marks=A.marks(REF))
    assert caught.value.code == "MARKS"
    for marks in ({"identity": "unverified"}, {**A.marks(REF), "more": "x"}, {"identity": "", "session": REF},
                  {"identity": "unverified", "session": "x" * 201}, ["unverified", REF]):
        with pytest.raises(P.PlanError) as caught:
            P.plan(pending().ask("approve"), root=db.root, stored=pending().read(), by=OWNER, at=S.server_time(),
                   owner_id=OWNER_ID, links=[], texts=None, episode_root=None, episode=None, repeat=None, marks=marks)
        assert caught.value.code == "MARKS", marks


# --- phase 3 (A-06): change and discard read the project's link to the record --------------------------------------


def pending_state():
    from tests.test_rc3_step3_store_plan import add_state

    db = approved()
    db.change(add_state("st_new"), by=MODEL)
    return db


def put_link(db, state_key):
    from app.core import rc3_step3_records as records

    link = records.new_link(KEY)
    link["ids"].append({"id": "C_NARIN_NEW", "stateKey": state_key, "from": "glossary", "by": "script:resolver"})
    db.docs[P.link_path(db.root, KEY)] = P.wrap(link)
    return db


def test_a_discard_is_refused_while_the_projects_link_uses_a_state_only_the_pending_version_has():
    loop = Loop(put_link(pending_state(), "st_new"), committed)
    result = decide(loop, "discard")
    assert result.outcome == S.REFUSED and result.code.startswith("LINK")
    assert not hasattr(loop, "watched")  # refused before any write transaction


def test_without_that_link_the_same_discard_is_written_and_the_link_is_watched_at_its_commit():
    loop = Loop(pending_state(), committed)
    result = decide(loop, "discard")
    assert result.outcome == S.WRITTEN
    assert loop.watched == {P.link_path(loop.db.root, KEY): None}  # its absence is what the commit must find
    linked = Loop(put_link(approved(), approved().read()["versions"][0]["doc"]["content"]["states"][0]["stateKey"]),
                  committed)
    assert run(linked.submit(linked.db.ask("change", ops=[design("shared.skin", "흰")]))).outcome == S.WRITTEN
    assert linked.watched == {P.link_path(linked.db.root, KEY): linked.db.docs[P.link_path(linked.db.root, KEY)]}


def test_the_planner_is_given_the_link_the_store_read():
    seen = []
    real = P.plan

    def spy(request, **given):
        seen.append(given["links"])
        return real(request, **given)

    loop = Loop(put_link(pending_state(), "st_new"), committed)
    import unittest.mock as mock

    with mock.patch.object(P, "plan", spy):
        decide(loop, "discard")
    assert seen == [[loop.db.docs[P.link_path(loop.db.root, KEY)]]]


@pytest.mark.parametrize(("was", "now", "changed"), [
    (None, (False, None), False), (None, (True, {}), True), ({"a": 1}, (False, None), True), ({"a": 1}, (True, {"a": 1}), False),
    ({"a": 1}, (True, {"a": 1.0}), True), ({"a": 1}, (True, {"a": 2}), True),
])
def test_a_watched_document_must_be_found_as_it_was_read(was, now, changed):
    assert (S.changed_watch({"p": was}, {"p": now}) == "p") is changed


def test_a_series_record_watches_nothing_since_none_is_written():
    assert S.watched_of(S.Snapshot({"head": None, "versions": [], "decisions": []}, None, []), "series/s1", KEY) == {}


# --- the phase-end undo of the store's decisions: what each surviving mutant showed untested (X-F packet §4.5) ---------


def test_what_the_server_says_of_who_decides_cannot_be_changed_afterwards():
    import dataclasses

    decider = S.decider_of({"kind": "approve"}, OWNER, frozenset({OWNER_ID}), REF)
    assert decider == S.Decider(owner_id=OWNER_ID, marks={"identity": "unverified", "session": REF})
    with pytest.raises(dataclasses.FrozenInstanceError):
        decider.owner_id = "u9"


@pytest.mark.parametrize("kind", ["approve", "discard"])
def test_a_machines_decision_is_refused_by_name_and_kind(kind):
    with pytest.raises(P.PlanError) as caught:
        S.decider_of({"kind": kind}, MODEL, frozenset({OWNER_ID}), REF)
    assert (caught.value.code, caught.value.detail) == (S.NOT_APPROVER, {"by": MODEL, "kind": kind})


def test_a_request_done_before_is_answered_only_while_its_project_keeps_its_records_here():
    loop = Loop(approved(), committed)
    request = loop.db.ask("change", ops=[design("shared.build", "큰 키")])
    assert run(loop.submit(request)).outcome == S.WRITTEN
    assert run(loop.submit(request)).outcome == S.REPEAT
    loop.project = {"seriesId": "s1"}  # the project names a series now: its records stay its own (owner, 2026-12-19)
    assert run(loop.submit(request)).outcome == S.REPEAT
    loop.project = None  # the project is gone
    result = run(loop.submit(request))
    assert (result.outcome, result.code) == (S.REFUSED, "NO_PROJECT")


def test_through_its_client_the_snapshot_reads_the_projects_link_to_the_record():
    from tests.test_rc3_step3_store import memory_store

    db = put_link(pending_state(), "st_new")
    client, store = memory_store(db)
    assert run(store.snapshot(db.root, KEY)).link == db.docs[P.link_path(db.root, KEY)]
    result = run(store.submit(raw(db.ask("discard")), root=db.root, by=OWNER, session_ref=REF))
    assert result.outcome == S.REFUSED and result.code.startswith("LINK")  # the link read through the client holds it
    del db.docs[P.link_path(db.root, KEY)]
    assert run(store.snapshot(db.root, KEY)).link is None


def test_a_document_the_commit_writes_is_compared_with_what_was_read_never_with_what_is_watched():
    from tests.test_rc3_step3_store import Memory

    path = "projects/p1/rc3Links/chr_1"
    client = Memory({path: {"doc": {"a": 1}}})
    store = S.Rc3Step3Store(client, approvers=(OWNER_ID,))
    sent = []
    writes = [{"op": "set", "path": path, "data": {"doc": {"a": 2}}}]
    run(store._write(writes, {path: {"doc": {"a": 1}}}, sent, {path: {"doc": {"a": 9}}}))
    assert sent == [True] and client.docs[path] == {"doc": {"a": 2}}
    watched = "projects/p1/rc3Characters/chr_2"
    with pytest.raises(S._Changed):
        run(store._write([{"op": "set", "path": path, "data": {"doc": {"a": 3}}}], {path: {"doc": {"a": 2}}}, [],
                         {watched: {"doc": {"b": 1}}}))


def test_a_read_the_planner_refuses_is_the_requests_refusal():
    def refused(loop, n):
        raise P.PlanError("ADDRESS", "x", what="record key")

    loop = Loop(approved(), committed, read=refused)
    result = run(loop.submit(loop.db.ask("change", ops=[design("shared.build", "큰 키")])))
    assert (result.outcome, result.code, result.detail, result.attempts, loop.reads) == (
        S.REFUSED, "ADDRESS", {"what": "record key"}, 0, 1)

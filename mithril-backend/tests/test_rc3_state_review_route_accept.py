"""RC4 SA-P4 P4-D-4d-2: accepting a staged value through the owner's answer route.

``POST /rc3-approvals/direction/state-review`` (owner decisions AS-1 to AS-19, D1 to D4):
- **D2.** Only an answer that may change the state (``accept_staged``, or one with ``supersedes``) reads the derived
  inputs, once, before the transaction, and only with the v2 readers on; a D-3 answer makes no read of its own, and
  without the readers an accept stays 422 ``answer_not_supported``.
- **AS-15.** Inside the transaction the fingerprint takes the run and the direction as the transaction read them; any
  failed read, drifted input, setting or run refuses with nothing written.
- **D3.** Every response adds ``changedScenes``, ``newItems`` and ``staleAnswers``.
- **D4.** With no readers registered, the full path refuses (409 ``derived_mismatch``).
- **Transactions.** A retried transaction decides again on fresh documents and writes once; concurrent requests share
  nothing. Accepting, and a change of mind, give back the expected derived state; strict v4 approval follows.

The whole direction job is real (``test_rc3_derived_golden.run_v4_job``); Firestore is the in-memory fake of
``test_rc3_state_review_answers``. Offline and $0; synthetic fixtures only.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.core import rc3_derived, rc3_workflow
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.services import firestore as fs
from app.services import rc3_derived_inputs as inputs_
from tests import test_rc3_derived_golden as golden
from tests import test_rc3_state_review_accept as acc
from tests.test_rc3_state_review_answers import OWNER, T0, app_env  # noqa: F401 - app_env is a fixture

RUN = ("projects", golden.PROJECT, "rc3Runs", "r")
DIRECTION = (*RUN, "directions", "d")
ANSWERS = (*DIRECTION, "stateAnswers")
FLAGS = golden.combos()["mode:shadow"]
REASON = "the staged posture is right"
SOURCES = ("list_earlier_ledger", "list_series_ledger", "entity_index", "episode_order", "list_abilities",
           "list_profiles")


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


@pytest.fixture
def staged(app_env, monkeypatch, registry):  # noqa: F811
    """A whole v4 direction job (every derived gate on, the registry in shadow) with one acceptable posture item, stored
    in the fake Firestore with its run; the readers on; the series' reads counted."""
    return _staged(app_env, monkeypatch)


@pytest.fixture
def staged_outfit(app_env, monkeypatch, registry):  # noqa: F811
    """The same job, with S03 also staging an outfit change it cannot source: accepting it moves a derived field."""
    ref03 = acc.s.ref_s03

    def s03():
        g = ref03()
        g["scene"]["shots"][0]["events"].append(acc.ev("change_outfit", acc.HOST, outfit="a red scarf", refs=[]))
        return g

    monkeypatch.setattr(acc.s, "ref_s03", s03)
    return _staged(app_env, monkeypatch)


def _staged(app_env, monkeypatch):  # noqa: F811
    doc, derivation, run = acc._job(monkeypatch)
    doc = {**doc, "createdAt": T0, "scriptDigest": run["views"]["scriptDigest"]}
    app_env.db.docs[RUN] = copy.deepcopy(run)
    app_env.db.docs[DIRECTION] = copy.deepcopy(doc)
    settings = route.get_settings()
    for name, value in {**FLAGS, "rc3_state_v2_readers_enabled": True}.items():
        monkeypatch.setattr(settings, name, value)
    fakes, reads = golden._Runs("plain", run, {}), []
    for name in SOURCES:
        real = getattr(fakes, name)

        async def counted(*a, _real=real, _name=name, **k):
            reads.append(_name)
            return await _real(*a, **k)

        monkeypatch.setattr(app_env.service, name, counted)

    class Converter:
        async def get_data(self, project_id):
            reads.append("glossary")
            return await golden._Converter("plain").get_data(project_id)

    monkeypatch.setattr("app.services.firestore.get_id_converter_service", lambda: Converter())
    item = acc._item(doc, "S03_WARNING", "posture")
    return SimpleNamespace(doc=doc, run=run, derivation=derivation, item=item, reads=reads, db=app_env.db,
                           service=app_env.service)


def _request(st, answer="accept_staged", supersedes=None, direction="d", item=None):
    return route.Rc3StateReviewAnswerRequest(project_id=golden.PROJECT, run_id="r", direction_id=direction,
                                             direction_digest=st.doc["directionDigest"], scene_id="S03_WARNING",
                                             item_id=(item or st.item)["id"], answer=answer, reason=REASON,
                                             supersedes=supersedes)


def _answer(st, *args, **kwargs):
    return asyncio.run(route.answer_rc3_state_review(_request(st, *args, **kwargs), OWNER))


def _written(st):
    """Everything the route may write (the direction and its answers): every document but the run."""
    return {p: copy.deepcopy(d) for p, d in st.db.docs.items() if p != RUN}


def _refused(st, *args, **kwargs) -> tuple[int, str, str]:
    before = _written(st)
    with pytest.raises(HTTPException) as raised:
        _answer(st, *args, **kwargs)
    assert _written(st) == before  # all or nothing: nothing written
    assert not any(path == RUN for t in st.db.transactions for _kind, path, _data in t.writes)  # never the run
    return raised.value.status_code, raised.value.detail["code"], raised.value.detail["message"]


def _stored(st):
    return [d for p, d in st.db.docs.items() if p[:-1] == ANSWERS]


def _derived(doc):
    return {k: doc[k] for k in rc3_derived.DERIVED_FIELDS if k in doc}


REPORT = {"changedScenes", "newItems", "staleAnswers"}


# --- accepting, and a change of mind ------------------------------------------------------------------------------------


def test_an_accept_writes_the_recomputed_state_in_one_commit(staged):
    out = _answer(staged)
    assert out["answer"]["answer"] == "accept_staged" and REPORT <= set(out)
    assert out["changedScenes"] == ["S03_WARNING"] and out["staleAnswers"] == []
    assert out["item"]["answer"]["answerId"] == out["answer"]["answerId"] and not out["item"]["open"]
    doc = staged.db.docs[DIRECTION]
    assert _stored(staged) == [out["answer"]]
    expected, left_out = staged.derivation.recompute(doc["sceneGraphs"])
    assert left_out == [] and _derived(doc) == expected  # the derived fields of the accepted state
    assert doc["derivedInputs"] == staged.doc["derivedInputs"]  # the job-time fingerprint is kept
    assert len(staged.db.transactions) == 1 and [w[0] for w in staged.db.transactions[0].writes] == ["create", "update"]
    assert staged.reads  # the inputs were read, before the transaction


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_a_change_of_mind_gives_back_the_job_s_derived_fields(staged, answer):
    accepted = _answer(staged)["answer"]
    out = _answer(staged, answer, supersedes=accepted["answerId"])
    doc = staged.db.docs[DIRECTION]
    assert out["answer"]["supersedes"] == accepted["answerId"] and out["changedScenes"] == ["S03_WARNING"]
    for name, value in _derived(staged.doc).items():  # byte for byte the job's own
        assert doc[name] == value, name
    replayed = rs.replay(staged.doc["sceneGraphs"], staged.doc["stateChain"],
                         rs.script_beats(staged.run["script"]), answers=[accepted, out["answer"]],
                         digest=staged.doc["directionDigest"])
    assert v2._canon(doc["sceneGraphs"]) == v2._canon(replayed["records"])


def test_an_accepted_event_moves_the_stored_derived_fields_and_a_change_of_mind_restores_them(staged_outfit):
    st = staged_outfit
    outfit = acc._item(st.doc, "S03_WARNING", rule="OUTFIT_WITHOUT_SOURCE")
    accepted = _answer(st, item=outfit)["answer"]
    doc = st.db.docs[DIRECTION]
    assert doc["shotStates"] != st.doc["shotStates"] and "a red scarf" in str(doc["shotStates"])
    expected, _ = st.derivation.recompute(doc["sceneGraphs"])
    assert _derived(doc) == expected  # recomputed over the accepted state, not the stored one
    _answer(st, "keep_inherited", supersedes=accepted["answerId"], item=outfit)
    assert _derived(st.db.docs[DIRECTION]) == _derived(st.doc)


def test_strict_v4_approval_follows_once_every_item_is_answered(staged):
    def approve(doc, reason=None):
        return rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "owner-1"}, strict=True,
                                              script_current=True, reason=reason)

    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        approve(staged.db.docs[DIRECTION])
    assert refused.value.code == "override_reason_required"  # the STATE_REVIEW code blocks normal approval
    _answer(staged)
    approval = approve(staged.db.docs[DIRECTION])
    assert approval["override"] is None and approval["checkErrorsAtApproval"] == []


# --- D2: who reads the inputs -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_a_d3_answer_makes_no_derived_input_read_and_keeps_its_result(staged, answer):
    out = _answer(staged, answer)
    assert staged.reads == [] and REPORT <= set(out)
    expected = rs.answer_item(staged.doc, scene_id="S03_WARNING", item_id=staged.item["id"], answer=answer,
                              reason=REASON, supersedes=None, direction_digest=staged.doc["directionDigest"],
                              beats=rs.script_beats(staged.run["script"]), script_current=True, replaced=False,
                              stored_answers=[], by={"uid": "owner-1", "role": "owner"}, at=out["answer"]["at"],
                              ids={"projectId": golden.PROJECT, "runId": "r", "directionId": "d"})
    assert out["answer"] == expected[0]
    assert {k: staged.db.docs[DIRECTION][k] for k in expected[1]} == expected[1]


def test_without_the_readers_an_accept_stays_unsupported(staged, monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_state_v2_readers_enabled", False)
    assert _refused(staged)[:2] == (422, "answer_not_supported")
    assert staged.reads == []


# --- AS-15 / R2: failed reads and drift ----------------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["list_earlier_ledger", "entity_index", "list_abilities", "list_profiles",
                                    "glossary", "get_run"])
def test_a_failed_read_refuses_with_nothing_written(staged, monkeypatch, source):
    async def down(*a, **k):
        raise RuntimeError(f"{source} down")

    if source == "glossary":
        monkeypatch.setattr("app.services.firestore.get_id_converter_service", lambda: SimpleNamespace(get_data=down))
    else:
        monkeypatch.setattr(staged.service, source, down)
    status, code, _message = _refused(staged)
    assert (status, code) == (409, "inputs_unavailable")


@pytest.mark.parametrize("drift", ["ledger", "settings", "assets", "run during the answer"])
def test_a_drifted_input_setting_or_run_refuses_with_nothing_written(staged, monkeypatch, drift):
    if drift == "ledger":
        monkeypatch.setattr(golden, "LEDGER", [*golden.LEDGER, golden._fact("ep1", golden.HOST, "condition", "bruised",
                                                                            key="bruise", scope="arc")])
    elif drift == "settings":
        monkeypatch.setattr(route.get_settings(), "rc3_sound_bed_enabled", False)
    elif drift == "assets":
        staged.db.docs[DIRECTION]["assets"] = [*staged.db.docs[DIRECTION]["assets"],
                                               {"asset_id": "CHAR:X", "kind": "character", "entity_ref": "X"}]
    else:  # the run changes after the inputs were read, before the transaction reads it
        real = staged.service.get_run

        async def get_run(project_id, run_id):
            run = await real(project_id, run_id)
            staged.db.docs[RUN] = {**staged.db.docs[RUN], "sceneTimelineOverrides": {"S99_ELSEWHERE": "dream"}}
            return run

        monkeypatch.setattr(staged.service, "get_run", get_run)
    status, code, message = _refused(staged)
    assert (status, code) == (409, "inputs_changed")
    named = {"ledger": "worldState", "settings": "settings", "assets": "assets",
             "run during the answer": "timelineOverrides"}[drift]
    assert named in message


def test_with_no_reader_registered_the_full_path_refuses(staged, monkeypatch, caplog):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    with caplog.at_level(logging.ERROR):
        assert _refused(staged)[:2] == (409, "derived_mismatch")
    assert any("refused" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)


# --- transactions and requests ------------------------------------------------------------------------------------------


def _retrying(monkeypatch, between=None):
    """Firestore's retry of a contended transaction: the first attempt's writes are dropped, and the function runs again
    on what the documents are then."""
    attempts = []

    def transactional(fn):
        async def run(transaction):
            attempts.append(1)
            await fn(transaction)
            transaction.writes.clear()
            if between:
                between()
            attempts.append(2)
            result = await fn(transaction)
            transaction.commit()
            return result

        return run

    monkeypatch.setattr(fs.firestore, "async_transactional", transactional)
    return attempts


def test_a_retried_transaction_decides_again_and_writes_once(staged, monkeypatch):
    attempts = _retrying(monkeypatch)
    calls = []
    real = rs.answer_item
    monkeypatch.setattr(route.rc3_state_review, "answer_item", lambda *a, **k: calls.append(1) or real(*a, **k))
    out = _answer(staged)
    assert attempts == [1, 2] and len(calls) == 2
    assert _stored(staged) == [out["answer"]] and out["changedScenes"] == ["S03_WARNING"]
    expected, _ = staged.derivation.recompute(staged.db.docs[DIRECTION]["sceneGraphs"])
    assert _derived(staged.db.docs[DIRECTION]) == expected
    assert staged.reads.count("glossary") == 2  # read once per request (abilities, relations), not per attempt


def test_a_retry_that_finds_a_newer_answer_refuses(staged, monkeypatch):
    def another_answer():
        other = v2.build_answer_record(staged.item, "keep_inherited", reason=REASON, by={"uid": "someone"},
                                       at="2026-11-16T14:00:00+00:00", direction_digest=staged.doc["directionDigest"])
        staged.db.docs[(*ANSWERS, other["answerId"])] = other

    _retrying(monkeypatch, between=another_answer)
    before = copy.deepcopy(staged.db.docs)
    with pytest.raises(HTTPException) as raised:
        _answer(staged)
    assert (raised.value.status_code, raised.value.detail["code"]) == (409, "answer_changed")
    assert {p: d for p, d in staged.db.docs.items() if p[:-1] != ANSWERS} == {
        p: d for p, d in before.items() if p[:-1] != ANSWERS}  # the direction is untouched


def test_concurrent_requests_share_nothing(staged):
    staged.db.docs[(*RUN, "directions", "d2")] = copy.deepcopy(staged.db.docs[DIRECTION])

    async def both():
        return await asyncio.gather(route.answer_rc3_state_review(_request(staged), OWNER),
                                    route.answer_rc3_state_review(_request(staged, direction="d2"), OWNER))

    one, two = asyncio.run(both())
    assert one["changedScenes"] == two["changedScenes"] == ["S03_WARNING"]
    first, second = staged.db.docs[DIRECTION], staged.db.docs[(*RUN, "directions", "d2")]
    assert _derived(first) == _derived(second) == staged.derivation.recompute(first["sceneGraphs"])[0]
    assert len([p for p in staged.db.docs if p[-2:-1] == ("stateAnswers",)]) == 2
    assert inputs_.recorded() == {}  # nothing a request read is kept after it


def test_a_refusal_carries_no_report_and_a_success_reports_the_newly_open_items(staged):
    status, code, _ = _refused(staged, "keep_inherited", supersedes="not-the-latest")
    assert (status, code) == (409, "answer_changed")
    out = _answer(staged, "restage")
    assert out["newItems"] == [] and out["changedScenes"] == ["S03_WARNING"]  # restage leaves the open item open

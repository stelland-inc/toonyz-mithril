"""Step 3 M1-6 phase 3 (A-06): resolves and answers through the store (``submit_links``), on the in-memory client of the
store's own tests. The emulator tests (``test_rc3_step3_store_emulator.py``) carry A1 and A6 through a real Firestore.
"""
from __future__ import annotations

import copy

import pytest

from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_store import NOW, Memory, _Collection, run
from tests.test_rc3_step3_store_plan import MODEL, OWNER, OWNER_ID, PROJECT

REF = "k1:" + "ab" * 32


class EpisodeMemory(Memory):
    def collection(self, path):
        return _Collection(self, path)


def a_store(docs=None):
    async def no_wait(seconds):
        pass

    docs = {"projects/p1": {}} if docs is None else docs
    client = EpisodeMemory(docs)
    return client, S.Rc3Step3Store(client, now=lambda: NOW, sleep=no_wait, draw=lambda a, b: 0.0, approvers=(OWNER_ID,))


def body(kind, n, glossary, **more):
    return {"requestId": f"{kind}_{n:06d}", "kind": kind, "reason": "the test's", "run": qa.run(glossary), **more}


def resolve(store, n, glossary, by=resolver.RESOLVER):
    return run(store.submit_links(body("resolve", n, glossary), root=PROJECT, by=by))


def answer(store, n, ids, reply, by=OWNER, session_ref=REF, glossary=qa.RUN_2):
    return run(store.submit_links(body("answer", n, glossary, questionIds=ids, reply=reply), root=PROJECT, by=by,
                                  session_ref=session_ref))


def episode(client):
    links = [(p.rsplit("/", 1)[1], d) for p, d in client.docs.items() if p.startswith("projects/p1/rc3Links/")]
    return L.episode_of(PROJECT, links, client.docs.get(L.guard_path(PROJECT)))


def keys(client):
    return sorted(p.rsplit("/", 1)[1] for p in client.docs
                  if p.count("/") == 3 and p.split("/")[2] in ("rc3Characters", "rc3Items"))


def twice():
    client, store = a_store()
    assert resolve(store, 1, qa.RUN_1).outcome == S.WRITTEN
    assert resolve(store, 2, qa.RUN_2).outcome == S.WRITTEN
    return client, store


def test_a1_the_second_run_on_the_first_then_the_owners_answer():
    client, store = a_store()
    first = resolve(store, 1, qa.RUN_1)
    assert first.answer == {"kind": "resolve", "held": 0, "attached": 0, "new": 4, "questions": 0, "links": 4}
    made = keys(client)
    assert len(made) == 4 and "projects/p1/rc3Step3/scope" in client.docs
    second = resolve(store, 2, qa.RUN_2)
    assert second.answer == {"kind": "resolve", "held": 1, "attached": 2, "new": 0, "questions": 1, "links": 2}
    assert keys(client) == made
    assert [q["name"] for q in run(store.questions(PROJECT, qa.run(qa.RUN_2)))["questions"]] == ["태오"]
    answered = answer(store, 3, ["C_TAEO"], {"answer": "new"})
    assert answered.answer == {"kind": "answer", "answered": 1, "records": 1, "states": 0, "links": 1}
    assert len(keys(client)) == 5 and run(store.questions(PROJECT, qa.run(qa.RUN_2)))["questions"] == []
    assert client.docs[L.answers_path(PROJECT, 1)]["meta"] == {"rules": P.RULES, "identity": "unverified", "session": REF}
    # what the answer created is no decision: its entry carries no marks
    taeo = episode(client).ids["C_TAEO"]
    assert set(client.docs[P.decision_path(PROJECT, taeo, 1)]["meta"]) == {"rules", "work"}
    for key in keys(client):
        read = run(store.read_record(PROJECT, key, replay=True))
        assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], []), key


def test_an_answer_that_adds_a_state_changes_the_record_and_its_link_in_one_commit():
    client, store = twice()
    dogyeom = episode(client).ids["C_DOGYEOM"]
    result = answer(store, 3, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}})
    assert result.answer == {"kind": "answer", "answered": 1, "records": 0, "states": 1, "links": 1}
    record = run(store.read_record(PROJECT, dogyeom, replay=True))
    assert record.history_errors == [] and record.history["head"]["pendingVersion"] is not None
    link = P.unwrap(client.docs[P.link_path(PROJECT, dogyeom)])
    assert records.link_errors(link, S.versions.current(record.history), from_series=False) == []
    assert episode(client).ids["C_TAEO"] == dogyeom


def test_a_link_request_is_done_once():
    client, store = twice()
    again = resolve(store, 2, qa.RUN_2)
    assert again.outcome == S.REPEAT and again.answer["attached"] == 2
    other = resolve(store, 2, qa.RUN_1)
    assert (other.outcome, other.code) == (S.REFUSED, "REQUEST_MISMATCH")
    by_another = resolve(store, 2, qa.RUN_2, by=MODEL)
    assert (by_another.outcome, by_another.code) == (S.REFUSED, "REQUEST_MISMATCH")


def test_a_run_that_says_nothing_new_writes_nothing():
    client, store = twice()
    before = copy.deepcopy(client.docs)
    result = resolve(store, 9, qa.RUN_2)
    assert (result.outcome, result.answer["questions"]) == (S.WRITTEN, 1) and client.docs == before


def test_a_commit_whose_answer_was_lost_is_settled_by_its_request_record():
    client, store = twice()
    client.lost = ["applied"]
    found = answer(store, 3, ["C_TAEO"], {"answer": "new"})
    assert (found.outcome, found.detail, found.attempts) == (S.WRITTEN, {"found": "its request record"}, 1)
    assert episode(client).answers == 1


def test_a_commit_not_applied_and_without_an_answer_is_tried_again_and_written():
    client, store = a_store()
    client.lost = ["not applied"]
    result = resolve(store, 1, qa.RUN_1)
    assert (result.outcome, result.attempts) == (S.WRITTEN, 2) and len(keys(client)) == 4


def test_while_every_commit_stays_without_an_answer_no_result_says_not_written():
    client, store = a_store()
    client.lost = ["not applied"] * 20
    result = resolve(store, 1, qa.RUN_1)
    assert (result.outcome, result.code, result.detail["written"]) == (S.BUSY, S.IN_DOUBT, "unknown")
    assert keys(client) == []



@pytest.mark.parametrize(("by", "ref", "code"), [
    (MODEL, REF, S.NOT_APPROVER), ("owner:u9", REF, S.NOT_APPROVER), (OWNER, None, S.SESSION_REF), (OWNER, "raw-id", S.SESSION_REF),
])
def test_only_an_approver_answers_with_a_session_reference(by, ref, code):
    client, store = twice()
    reads = len(client.gets)
    result = answer(store, 3, ["C_TAEO"], {"answer": "new"}, by=by, session_ref=ref)
    assert (result.outcome, result.code, result.attempts) == (S.REFUSED, code, 0) and len(client.gets) == reads


def test_a_person_not_on_the_list_resolves_nothing_and_a_series_root_is_out_of_reach():
    client, store = a_store()
    assert resolve(store, 1, qa.RUN_1, by="owner:u9").code == S.NOT_APPROVER
    result = run(store.submit_links(body("resolve", 2, qa.RUN_1), root="series/s1", by=resolver.RESOLVER))
    assert (result.code, client.gets) == ("SERIES_GATE_CLOSED", [])


@pytest.mark.parametrize("damage", [
    lambda b: {**b, "extra": 1}, lambda b: {k: v for k, v in b.items() if k != "reason"}, lambda b: {**b, "reason": " "},
    lambda b: {**b, "kind": "erase"}, lambda b: {**b, "run": "x"},
    lambda b: {**b, "run": [{"name": "x"}]}, lambda b: {**b, "run": [{**b["run"][0], "ids": []}]},
    lambda b: {**b, "run": [{**b["run"][0], "from": "page"}]}, lambda b: [b],
])
def test_a_link_request_has_exactly_its_fields(damage):
    client, store = a_store()
    result = run(store.submit_links(damage(body("resolve", 1, qa.RUN_1)), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, client.gets) == (S.REFUSED, "REQUEST", [])


def test_an_answer_carries_a_reply():
    client, store = twice()
    result = run(store.submit_links({**body("answer", 3, qa.RUN_2, questionIds=["C_TAEO"], reply="new")}, root=PROJECT,
                                    by=OWNER, session_ref=REF))
    assert (result.outcome, result.code) == (S.REFUSED, "REQUEST")


def test_an_answer_to_a_question_no_longer_asked_is_refused():
    client, store = twice()
    assert answer(store, 3, ["C_TAEO"], {"answer": "new"}).outcome == S.WRITTEN
    result = answer(store, 4, ["C_TAEO"], {"answer": "new"})
    assert (result.outcome, result.code) == (S.REFUSED, "QUESTION_GONE")


def test_a_link_written_around_the_store_is_refused_and_logged(caplog):
    client, store = twice()
    del client.docs[L.guard_path(PROJECT)]
    result = resolve(store, 5, qa.RUN_1)
    assert (result.outcome, result.code) == (S.REFUSED, L.EPISODE_STORED)
    assert any(r.levelname == "ERROR" for r in caplog.records)


def test_a_project_that_names_a_series_is_refused():
    client, store = twice()
    client.docs["projects/p1"] = {"seriesId": "s1"}
    assert resolve(store, 5, qa.RUN_1).code == "SERIES_GATE_CLOSED"
    with pytest.raises(P.PlanError):
        run(store.questions(PROJECT, qa.run(qa.RUN_2)))


def test_the_link_request_record_is_the_stores():
    client, store = a_store()
    resolve(store, 1, qa.RUN_1)
    stored = P.read_doc(client.docs[S.link_request_path(PROJECT, "resolve_000001")])
    assert set(stored) == {"requestId", "hash", "kind", "by", "at", "answer"}
    assert stored["hash"] == S.link_request_hash(body("resolve", 1, qa.RUN_1)) and stored["by"] == resolver.RESOLVER


def test_a_link_request_writes_nothing_outside_its_project():
    assert S.link_writes_errors([{"op": "set", "path": "projects/p2/rc3Links/x", "data": {}}], PROJECT)
    assert S.link_writes_errors([{"op": "delete", "path": "projects/p1/rc3Links/x", "data": {}}], PROJECT)
    assert S.link_writes_errors([{"op": "set", "path": "projects/p1/a", "data": {}}] * 2, PROJECT)
    assert S.link_writes_errors([{"op": "set", "path": f"projects/p1/x/{n}", "data": {}} for n in range(451)], PROJECT)
    assert S.link_writes_errors([{"op": "set", "path": "projects/p1/x/1", "data": {"a": float("nan")}}], PROJECT)
    assert S.link_writes_errors([{"op": "create", "path": "projects/p1/x/1", "data": {"a": 1}}], PROJECT) == []


def test_a_request_id_is_one_the_store_takes():
    client, store = a_store()
    result = run(store.submit_links({**body("resolve", 1, qa.RUN_1), "requestId": "short"}, root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, client.gets) == (S.REFUSED, "ADDRESS", [])

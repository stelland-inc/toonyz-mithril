"""Step 3 M1-6 phase 3 (A-06): resolves and answers through the store (``submit_links``), on the in-memory client of the
store's own tests. The emulator tests (``test_rc3_step3_store_emulator.py``) carry A1 and A6 through a real Firestore.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json

import pytest
from google.api_core import exceptions as gexc

from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_store import NOW, READ_ONLY, WRITE, Memory, _Collection, chained, run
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


@pytest.mark.xfail(strict=True, reason="CD-81 planned links: expected values sealed before the code")
def test_a1_the_second_run_on_the_first_then_the_owners_answer():
    client, store = a_store()
    first = resolve(store, 1, qa.RUN_1)
    assert first.answer == {"kind": "resolve", "held": 0, "attached": 0, "new": 4, "questions": 0, "links": 4,
                            "places": {"held": 0, "attached": 0, "new": 0, "questions": 0}}
    made = keys(client)
    assert len(made) == 4 and "projects/p1/rc3Step3/scope" in client.docs
    second = resolve(store, 2, qa.RUN_2)
    assert second.answer == {"kind": "resolve", "held": 1, "attached": 2, "new": 0, "questions": 1, "links": 2,
                             "places": {"held": 0, "attached": 0, "new": 0, "questions": 0}}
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


# --- the phase-end undo of the store's link path: what each surviving mutant showed untested (X-F packet §4.5) -------


def test_the_names_a_route_and_firestore_see_are_fixed():
    assert (S.NOT_APPROVER, S.SESSION_REF, S.STORE_SCOPE) == ("NOT_APPROVER", "SESSION_REF", "STORE_SCOPE")
    assert (S.RESOLVE, S.ANSWER, S.LINK_REQUESTS) == ("resolve", "answer", "rc3LinkRequests")
    assert S.link_request_path(PROJECT, "resolve_000001") == "projects/p1/rc3LinkRequests/resolve_000001"


def test_a_request_id_the_store_does_not_take_is_named_in_the_refusal():
    client, store = a_store()
    result = run(store.submit_links({**body("resolve", 1, qa.RUN_1), "requestId": "short"}, root=PROJECT, by=resolver.RESOLVER))
    assert (result.code, result.detail) == ("ADDRESS", {"what": "request ID"})
    with pytest.raises(P.PlanError) as caught:
        S.link_request_path(PROJECT, "x/y_000001")
    assert caught.value.detail == {"what": "request ID"}


def test_a_reply_too_deep_for_a_request_is_refused_before_anything_is_read():
    client, store = twice()
    reads = len(client.gets)
    deep = {"answer": "new"}
    for _ in range(80):
        deep = {"answer": "new", "more": deep}
    result = run(store.submit_links(body("answer", 3, qa.RUN_2, questionIds=["C_TAEO"], reply=deep), root=PROJECT, by=OWNER,
                                    session_ref=REF))
    assert (result.outcome, result.code, len(client.gets)) == (S.REFUSED, "REQUEST", reads)


def test_a_run_may_carry_what_the_script_names_and_each_id_is_whole():
    given = body("resolve", 1, qa.RUN_1)
    from_script = {**given, "run": [{**given["run"][0], "from": "script"}, *given["run"][1:]]}
    assert S.link_request_of(from_script) == from_script
    entry = given["run"][0]
    for ids in ([{"id": entry["ids"][0]["id"]}], [{"id": " ", "ageCategory": None}], ["C_X"]):
        with pytest.raises(P.PlanError) as caught:
            S.link_request_of({**given, "run": [{**entry, "ids": ids}]})
        assert caught.value.code == "REQUEST", ids


def test_a_link_requests_hash_is_of_its_body_in_one_fixed_form():
    given = body("resolve", 1, qa.RUN_1)
    expected = hashlib.sha256(json.dumps(given, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    assert S.link_request_hash(given) == expected
    assert S.link_request_hash(dict(reversed(list(given.items())))) == expected  # the order of its fields says nothing


def test_what_an_episode_read_holds_cannot_be_changed_afterwards():
    client, store = twice()
    read = run(store._read_episode(PROJECT, None))
    with pytest.raises(dataclasses.FrozenInstanceError):
        read.answers = []


def test_a_linked_record_that_cannot_be_read_is_refused_and_logged(caplog):
    client, store = twice()
    hayun = episode(client).ids["C_HAYUN"]
    head = P.record_path(PROJECT, hayun)
    for path in [p for p in client.docs if p == head or p.startswith(f"{head}/")]:
        del client.docs[path]  # the record is gone whole: its link names nothing that can be read
    caplog.clear()
    result = resolve(store, 5, qa.RUN_1)
    assert (result.outcome, result.code, result.detail) == (S.REFUSED, "HISTORY", {"key": hayun})
    assert any(r.levelname == "ERROR" for r in caplog.records)


def test_a_linked_record_whose_log_does_not_make_its_head_is_refused():
    client, store = twice()
    hayun = episode(client).ids["C_HAYUN"]
    stored = S.snapshot_of(client.docs[P.record_path(PROJECT, hayun)], [], [], None).stored
    with pytest.raises(P.PlanError) as caught:
        S.current_records(S.EpisodeRead((None, None), episode(client), [], {hayun: stored}, frozenset(), None))
    assert (caught.value.code, caught.value.detail) == ("HISTORY", {"key": hayun})


def test_a_linked_record_holding_a_document_where_none_belongs_is_refused():
    client, store = twice()
    hayun = episode(client).ids["C_HAYUN"]
    client.docs[f"{P.record_path(PROJECT, hayun)}/versions/stray"] = {"doc": {}, "meta": {"rules": P.RULES}}
    result = resolve(store, 5, qa.RUN_1)
    assert (result.outcome, result.code, result.detail) == (S.REFUSED, "STORED", {"key": hayun})


def test_what_is_wrong_with_a_link_requests_writes_is_said_exactly():
    assert S.link_writes_errors([7], PROJECT) == ["None: not a write of this project", "a document written twice"]
    nan = S.link_writes_errors([{"op": "set", "path": "projects/p1/x/1", "data": {"a": float("nan")}}], PROJECT)
    assert len(nan) == 1 and nan[0].startswith("projects/p1/x/1: ") and len(nan[0]) > len("projects/p1/x/1: ")
    many = S.link_writes_errors([{"op": "set", "path": f"projects/p1/x/{n}", "data": {}} for n in range(451)], PROJECT)
    assert many == ["451 writes in one commit"]
    assert S.link_writes_errors([{"op": "set", "path": "projects/p1/a", "data": {}}] * 2, PROJECT) == ["a document written twice"]


def test_a_plan_whose_writes_leave_the_project_is_a_defect_and_nothing_is_written(monkeypatch, caplog):
    client, store = a_store()
    real = L.plan_resolve

    def outside(*args, **kwargs):
        done = real(*args, **kwargs)
        return dataclasses.replace(done, links=[*done.links, {"op": "set", "path": "projects/p2/rc3Links/chr_x", "data": {}}])

    monkeypatch.setattr(L, "plan_resolve", outside)
    before = copy.deepcopy(client.docs)
    result = resolve(store, 1, qa.RUN_1)
    assert (result.outcome, result.code, result.defect) == (S.REFUSED, S.STORE_WRITES, True) and client.docs == before


def test_a_link_request_reads_in_one_read_only_transaction_and_writes_in_one_other():
    client, store = a_store()
    assert resolve(store, 1, qa.RUN_1).outcome == S.WRITTEN
    assert client.transactions == [READ_ONLY, WRITE]


def test_a_run_that_says_nothing_new_makes_no_write_transaction():
    client, store = twice()
    client.transactions.clear()
    result = resolve(store, 9, qa.RUN_2)
    assert (result.outcome, result.attempts, client.transactions) == (S.WRITTEN, 0, [READ_ONLY])


def test_a_linked_record_changed_before_the_commit_is_read_and_planned_again():
    client, store = twice()
    hayun = P.record_path(PROJECT, episode(client).ids["C_HAYUN"])
    real, tries = store._write, []

    async def write(writes, before, sent, watched=None):
        tries.append(watched)
        if len(tries) > 1:
            return await real(writes, before, sent, watched)
        kept = client.docs[hayun]
        client.docs[hayun] = {**kept, "meta": {**kept["meta"], "changed": 1}}  # another commit, between read and commit
        try:
            return await real(writes, before, sent, watched)
        finally:
            client.docs[hayun] = kept

    store._write = write
    result = answer(store, 3, ["C_TAEO"], {"answer": "new"})
    assert (result.outcome, result.attempts) == (S.WRITTEN, 2) and hayun in tries[0]


class LinkLoop:
    """The store on the in-memory client, with the test's clock, waits and draws, and hooks around its episode reads, write
    transactions and settling readings (``read(loop, n)``, ``write(loop, real, writes, before, sent, watched)``,
    ``record(loop, n)``), as ``tests.test_rc3_step3_store.Loop`` is for one record."""

    def __init__(self, write=None, read=None, record=None, draw=lambda a, b: b, client_store=None):
        self.clock, self.waits, self.limits, self.reads, self.record_reads, self.written = 0.0, [], [], 0, 0, []
        self.client, self.store = client_store or a_store()
        self.store._monotonic, self.store._sleep, self.store._draw = (lambda: self.clock), self.sleep, self.draw
        self._draw = draw
        real_read, real_write, real_now = self.store._read_episode, self.store._write, self.store._read_now

        async def read_episode(root, request_id):
            self.reads += 1
            if read is not None:
                read(self, self.reads)
            return await real_read(root, request_id)

        async def write_(writes, before, sent, watched=None):
            self.written.append(writes)
            if write is None:
                return await real_write(writes, before, sent, watched)
            return await write(self, real_write, writes, before, sent, watched)

        async def read_now(paths):
            self.record_reads += 1
            if record is not None:
                record(self, self.record_reads)
            return await real_now(paths)

        self.store._read_episode, self.store._write, self.store._read_now = read_episode, write_, read_now

    def draw(self, a, b):
        self.limits.append(b)
        return self._draw(a, b)

    async def sleep(self, seconds):
        self.waits.append(seconds)
        self.clock += seconds

    def apply(self, writes):
        """A commit Firestore applied after all."""
        self.client.docs.update({w["path"]: copy.deepcopy(w["data"]) for w in writes})


def colliding(loop, real, writes, before, sent, watched):
    raise S._Changed(writes[0]["path"])


def sent_then(error, times=None):
    """The commit is handed to Firestore, not applied, and ``error`` comes back (the first ``times`` times)."""
    async def write(loop, real, writes, before, sent, watched):
        if times is not None and len(loop.written) > times:
            return await real(writes, before, sent, watched)
        sent.append(True)
        raise error
    return write


def test_collisions_before_the_commit_are_tried_again_until_the_attempts_or_the_time_run_out():
    loop = LinkLoop(colliding, draw=lambda a, b: 0.0)  # no wait at all: every attempt
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    path = loop.written[-1][0]["path"]
    assert (result.outcome, result.code, result.detail, result.attempts, loop.record_reads) == (
        S.BUSY, S.COLLIDED, {"path": path, "written": False}, S.ATTEMPTS, 0)
    assert loop.limits == [2.0, 4.0, 8.0, 8.0, 8.0, 8.0, 8.0] and keys(loop.client) == []
    longest = LinkLoop(colliding)  # every wait its longest: 2 + 4 + 8, then the 6 s left
    result = run(longest.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.attempts, longest.waits, longest.clock) == (S.BUSY, 5, [2.0, 4.0, 8.0, 6.0], 20.0)


def test_a_read_that_is_not_answered_is_tried_again_and_a_refused_one_is_not():
    def once(error):
        def read(loop, n):
            if n == 1:
                raise error
        return read

    loop = LinkLoop(read=once(gexc.ServiceUnavailable("the read was not answered")))
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.attempts, loop.reads) == (S.WRITTEN, 1, 2)
    loop = LinkLoop(read=once(gexc.PermissionDenied("no")))
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, result.attempts, loop.reads) == (S.REFUSED, S.FIRESTORE_REFUSED, 0, 1)


def test_a_refused_commit_that_was_sent_stays_in_doubt_and_is_not_tried_again():
    loop = LinkLoop(sent_then(gexc.InvalidArgument("refused")))
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, result.detail, result.attempts, len(loop.written)) == (
        S.BUSY, S.IN_DOUBT, {"written": "unknown", "commit": "InvalidArgument", "then": "FIRESTORE_REFUSED"}, 1, 1)


def test_a_commit_in_doubt_after_the_sdks_attempts_ran_out_is_named_by_its_cause():
    exhausted = chained(ValueError(f"{S._RETRIES_EXHAUSTED}1 attempts."), cause=gexc.Aborted("x"))
    loop = LinkLoop(sent_then(exhausted), draw=lambda a, b: 0.0)
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        S.BUSY, S.IN_DOUBT, {"written": "unknown", "commit": "Aborted", "then": "Aborted"}, S.ATTEMPTS)


def junk_link(loop, n):
    if n == 2:  # the episode is not as the store writes it any more: the plan is refused
        loop.client.docs["projects/p1/rc3Links/chr_junk"] = {"doc": "x", "meta": {"rules": P.RULES}}


def test_a_refusal_while_a_commit_is_in_doubt_reads_first_and_never_says_not_written(caplog):
    loop = LinkLoop(sent_then(gexc.DeadlineExceeded("no answer"), times=1), read=junk_link)
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, result.detail, loop.record_reads) == (
        S.BUSY, S.IN_DOUBT, {"written": "unknown", "commit": "DeadlineExceeded", "then": L.EPISODE_STORED}, 2)
    # the first commit was applied after all, and the reading of the refusal finds it: written, this call's own
    late = LinkLoop(sent_then(gexc.DeadlineExceeded("no answer"), times=1), read=junk_link,
                    record=lambda loop, n: n == 2 and loop.apply(loop.written[0]))
    result = run(late.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.detail, result.attempts) == (S.WRITTEN, {"found": "its request record"}, 1)


def test_a_refusal_with_no_commit_in_doubt_reads_nothing_more_and_is_not_logged_as_an_error(caplog):
    loop = LinkLoop(client_store=twice())
    assert run(loop.store.submit_links(body("answer", 3, qa.RUN_2, questionIds=["C_TAEO"], reply={"answer": "new"}),
                                       root=PROJECT, by=OWNER, session_ref=REF)).outcome == S.WRITTEN
    caplog.clear()
    result = run(loop.store.submit_links(body("answer", 4, qa.RUN_2, questionIds=["C_TAEO"], reply={"answer": "new"}),
                                         root=PROJECT, by=OWNER, session_ref=REF))
    assert (result.outcome, result.code, loop.record_reads) == (S.REFUSED, "QUESTION_GONE", 0)
    assert not [r for r in caplog.records if r.levelname == "ERROR"]


def test_a_settling_reading_that_fails_leaves_the_commit_in_doubt_and_the_next_attempt_goes_on():
    def fails(loop, n):
        if n == 1:
            raise gexc.ServiceUnavailable("the reading was not answered")

    loop = LinkLoop(sent_then(gexc.DeadlineExceeded("no answer"), times=1), record=fails)
    result = run(loop.store.submit_links(body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.attempts, loop.record_reads) == (S.WRITTEN, 2, 1) and len(keys(loop.client)) == 4


def test_a_body_that_is_no_map_is_refused_as_of_no_kind():
    client, store = a_store()
    result = run(store.submit_links([body("resolve", 1, qa.RUN_1)], root=PROJECT, by=resolver.RESOLVER))
    assert (result.outcome, result.code, result.detail, client.gets) == (S.REFUSED, "REQUEST", {"kind": None}, [])

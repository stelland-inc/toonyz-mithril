"""RC4 SA-P4 P4-D-3: the owner answers a v4 direction's review items (OD-2).

Owner decisions: D-1 (``keep_inherited`` and ``restage`` only), D-2 (immutable ``stateAnswers/{answerId}`` records,
read inside the transaction, with the server's identity and time), D-3 (the whole chain replayed; unaffected scenes
reproduced exactly), D-4 (``supersedes`` must be the item's latest answer; stale answers listed), D-5 / K-3 (the
rejected repair survives), D-7 (all or nothing: 409 ``state_mismatch``), D-8 (404 without the v4 setting; 409 for a v1
direction), D-9 (the owner only), D-10 (refused when approved, replaced by a newer direction of the run, changed, on a
changed script, with ``STAGING_FAILED`` or ``state_unavailable``, or for an unwalked scene's item), D-11 (a reason of
at least 10 characters). Every direction here is staged by ``stage_scenes``' real v4 path with fake staging calls, and
Firestore is an in-memory fake whose transaction applies its writes only when it commits. Offline and $0."""

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_approvals as route
from app.core import rc3_state_review as rs
from app.core import rc3_workflow as wf
from app.services import firestore as fs
from tests import rc4_e1_support as s
from tests.test_rc3_state_review import _bad_s03, _episode, _unasked

T0 = datetime(2026, 11, 16, 9, 0, tzinfo=UTC)
OWNER = SimpleNamespace(uid="owner-1", role="user")
IDS = {"projectId": "p", "runId": "r", "directionId": "d"}
REASON = "the inherited state is right here"


async def _staged(s03=None, **v4):
    """S02 accepted, S03 in review (an unmapped move whose repair call failed, unless ``s03`` says otherwise)."""
    script, records, chain, _beats = await _episode(
        ("S02_MEETING", "S03_WARNING"), {"S02_MEETING": [s.ref_s02()],
                                         "S03_WARNING": s03 or [_bad_s03(), RuntimeError("repair failed")]}, **v4)
    doc = {"status": "ready", "direction": {"shots": []}, "directionDigest": "dd", "scriptDigest": "s1",
           "checkErrors": rs.state_codes(records), "stateValidationSummary": rs.summary(records), "stateChain": chain,
           "sceneGraphs": records, "createdAt": T0}
    return doc, {"script": script, "views": {"scriptDigest": "s1"}}


def _open(doc, scene="S03_WARNING"):
    return [i for i in doc["sceneGraphs"][scene]["stateValidation"]["reviewItems"] if i["open"]]


def _answer(doc, run, stored, item, answer="keep_inherited", *, supersedes=None, at="2026-11-16T10:00:00.000001+00:00",
            scene="S03_WARNING", replaced=False, script_current=True, reason=REASON):
    return rs.answer_item(doc, scene_id=scene, item_id=item["id"], answer=answer, reason=reason,
                          supersedes=supersedes, direction_digest="dd", beats=rs.script_beats(run["script"]),
                          script_current=script_current, replaced=replaced, stored_answers=stored,
                          by={"uid": "owner-1", "role": "owner"}, at=at, ids=IDS)


def _after(doc, fields):
    return {**doc, **copy.deepcopy(fields)}


def _codes(doc, scene="S03_WARNING"):
    return [c for c in doc["checkErrors"] if c.startswith(f"STATE_REVIEW:{scene}:")]


# --- D-1: the two answers ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_keep_inherited_closes_one_item_and_changes_nothing_else():
    doc, run = await _staged()
    doc["checkErrors"] = ["UNKNOWN_ASSET:a1", *doc["checkErrors"]]  # a direction check code, kept in place
    first, second = _open(doc)[:2]
    record, fields = _answer(doc, run, [], first)
    assert record["answer"] == "keep_inherited" and record["by"] == {"uid": "owner-1", "role": "owner"}
    assert (record["sceneId"], record["itemId"], record["directionDigest"]) == ("S03_WARNING", first["id"], "dd")
    assert {k: record[k] for k in ("projectId", "runId", "directionId")} == IDS
    assert record["effectiveValue"] == record["inheritedValue"] and record["provenance"] == "inherited"
    assert record["supersedes"] is None and record["stale"] is False and record["mechanism"] is None
    now = _after(doc, fields)
    assert rs.changed_scenes(doc["sceneGraphs"], now["sceneGraphs"]) == ["S03_WARNING"]  # S02 byte for byte
    items = {i["id"]: i for i in now["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]}
    assert items[first["id"]]["open"] is False and items[first["id"]]["answer"]["answerId"] == record["answerId"]
    assert items[second["id"]]["open"] is True
    validation, before = now["sceneGraphs"]["S03_WARNING"]["stateValidation"], doc["sceneGraphs"]["S03_WARNING"]
    assert validation["effectiveExit"] == before["stateValidation"]["effectiveExit"]  # no state changed
    assert now["checkErrors"][0] == "UNKNOWN_ASSET:a1"
    assert now["stateValidationSummary"] == rs.summary(now["sceneGraphs"])


@pytest.mark.asyncio
async def test_answering_every_item_clears_the_scene_and_the_direction_approves_clean():
    doc, run = await _staged()
    assert _codes(doc) and doc["stateValidationSummary"]["reviewScenes"] == ["S03_WARNING"]
    stored = []
    for n, item in enumerate(_open(doc)):
        record, fields = _answer(doc, run, stored, item, at=f"2026-11-16T10:00:0{n}+00:00")
        doc, stored = _after(doc, fields), [*stored, record]
    assert doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["status"] == "accepted"
    assert doc["checkErrors"] == [] and doc["stateValidationSummary"]["status"] == "accepted"
    approval = wf.approve_direction(doc, "dd", {"id": "owner-1"}, strict=True, script_current=True)
    assert approval["override"] is None and approval["checkErrorsAtApproval"] == []


@pytest.mark.asyncio
async def test_restage_records_the_intent_and_the_code_stays():
    doc, run = await _staged()
    item = _open(doc)[0]
    record, fields = _answer(doc, run, [], item, "restage")
    now = _after(doc, fields)
    after = {i["id"]: i for i in now["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]]
    assert record["answer"] == "restage" and after["open"] is True and after["answer"]["answer"] == "restage"
    assert _codes(now) == _codes(doc) and now["stateValidationSummary"]["reviewScenes"] == ["S03_WARNING"]
    with pytest.raises(wf.ApprovalRefusedError):
        wf.approve_direction(now, "dd", {"id": "owner-1"}, strict=True, script_current=True)


@pytest.mark.asyncio
async def test_a_change_of_mind_supersedes_the_item_s_latest_answer_only():
    doc, run = await _staged()
    item = _open(doc)[0]
    first, fields = _answer(doc, run, [], item, "restage", at="2026-11-16T10:00:01+00:00")
    doc, stored = _after(doc, fields), [first]
    for stale_view in (None, "0000000000000000"):
        with pytest.raises(rs.StateReviewRefusedError) as refused:
            _answer(doc, run, stored, item, supersedes=stale_view, at="2026-11-16T10:00:02+00:00")
        assert refused.value.code == "answer_changed" and refused.value.status == 409
    second, fields = _answer(doc, run, stored, item, supersedes=first["answerId"], at="2026-11-16T10:00:03+00:00")
    assert second["supersedes"] == first["answerId"]
    now = _after(doc, fields)
    assert {i["id"]: i for i in now["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]][
        "open"] is False


@pytest.mark.asyncio
async def test_accepting_a_staged_value_is_refused():
    doc, run = await _staged()
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        _answer(doc, run, [], _open(doc)[0], "accept_staged")
    assert (refused.value.code, refused.value.status) == ("answer_not_supported", 422)


# --- D-10 and D-11: refusals, before anything is written ---------------------------------------------------------------


@pytest.mark.parametrize(("change", "code", "status"), [
    ("v1", "not_v4", 409), ("approved", "direction_approved", 409), ("replaced", "direction_replaced", 409),
    ("digest", "direction_changed", 409), ("script", "script_changed", 409),
    ("staging failed", "rerun_required", 409), ("state unavailable", "rerun_required", 409),
    ("scene", "item_not_found", 404), ("item", "item_not_found", 404), ("reason", "reason_required", 422),
])
@pytest.mark.asyncio
async def test_every_refusal_has_its_code(change, code, status):
    doc, run = await _staged()
    item, kwargs = _open(doc)[0], {}
    if change == "v1":
        del doc["stateValidationSummary"]
    elif change == "approved":
        doc["approval"] = {"directionDigest": "dd"}
    elif change == "replaced":
        kwargs["replaced"] = True
    elif change == "digest":
        doc["directionDigest"] = "other"
    elif change == "script":
        kwargs["script_current"] = False
    elif change == "staging failed":
        doc["checkErrors"] = [*doc["checkErrors"], "STAGING_FAILED:S09"]
    elif change == "state unavailable":
        doc["checkErrors"] = [*doc["checkErrors"], "state_unavailable:shotStates"]
    elif change == "scene":
        kwargs["scene"] = "S99"
    elif change == "item":
        item = {**item, "id": "0000000000000000"}
    else:
        kwargs["reason"] = "too short"
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        _answer(doc, run, [], item, **kwargs)
    assert (refused.value.code, refused.value.status) == (code, status)


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
@pytest.mark.asyncio
async def test_an_unwalked_scene_s_item_is_re_run_only(kind, monkeypatch):
    if kind == "ROOM_UNAVAILABLE":
        doc, run = await _staged([s.ref_s03()], unavailable=frozenset({"L_HOST_STUDIO_APARTMENT"}))
    else:
        from app.core import rc3_state_v2 as v2

        real = v2._evaluate

        def boom(scene, *a, **k):
            if scene.get("sceneId") == "S03_WARNING":
                raise KeyError("broken")
            return real(scene, *a, **k)
        with monkeypatch.context() as patch:
            patch.setattr(v2, "_evaluate", boom)
            doc, run = await _staged([s.ref_s03()])
    assert "STATE_UNVERIFIED:S03_WARNING" in doc["checkErrors"]
    item = _open(doc)[0]
    for answer in ("keep_inherited", "restage"):
        with pytest.raises(rs.StateReviewRefusedError) as refused:
            _answer(doc, run, [], item, answer)
        assert (refused.value.code, refused.value.status) == ("not_answerable", 409)


@pytest.mark.parametrize("tamper", ["no chain", "a scene's state", "the codes", "the summary"])
@pytest.mark.asyncio
async def test_a_state_that_cannot_be_reproduced_is_a_mismatch(tamper):
    doc, run = await _staged()
    if tamper == "no chain":
        doc["stateChain"] = None
    elif tamper == "a scene's state":
        doc["sceneGraphs"]["S02_MEETING"]["stateValidation"]["effectiveExit"]["characters"] = {}
    elif tamper == "the codes":
        doc["checkErrors"] = []
    else:
        doc["stateValidationSummary"]["reviewScenes"] = []
    why = {"no chain": "no verified state chain"}.get(tamper, "not reproduced")
    with pytest.raises(rs.StateMismatchError, match=why):
        _answer(doc, run, [], _open(doc)[0])


@pytest.mark.parametrize("tamper", ["another scene", "the target's state", "the item's answer"])
@pytest.mark.asyncio
async def test_an_answer_that_would_change_more_than_its_item_is_a_mismatch(tamper, monkeypatch):
    """Neither answer changes a state (D-1), so the check is defensive: a replay that did would be refused."""
    doc, run = await _staged()
    real, calls = rs.replay, []

    def replay(*a, **k):
        out = real(*a, **k)
        calls.append(1)
        if len(calls) == 2:  # the replay with the new answer
            records = out["records"]
            if tamper == "another scene":
                records["S02_MEETING"]["stateValidation"]["status"] = "review"
            elif tamper == "the target's state":
                records["S03_WARNING"]["stateValidation"]["effectiveExit"]["characters"] = {}
            else:
                for item in records["S03_WARNING"]["stateValidation"]["reviewItems"]:
                    item["answer"] = None
        return out

    monkeypatch.setattr(rs, "replay", replay)
    with pytest.raises(rs.StateMismatchError):
        _answer(doc, run, [], _open(doc)[0])


@pytest.mark.asyncio
async def test_the_same_answer_cannot_be_recorded_twice():
    doc, run = await _staged()
    item = _open(doc)[0]
    first, fields = _answer(doc, run, [], item, "restage", at="2026-11-16T10:00:01+00:00")
    with pytest.raises(rs.StateReviewRefusedError) as refused:  # the same item, answer, owner and time
        _answer(_after(doc, fields), run, [first], item, "restage", at="2026-11-16T10:00:01+00:00",
                supersedes=first["answerId"])
    assert refused.value.code == "answer_changed"


# --- D-5 and D-4 ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_rejected_repair_survives_every_answer_and_change_of_mind():
    doc, run = await _staged([_bad_s03(), _unasked()])
    stored_finding = [f for f in doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["findings"]
                      if f["rule"] == rs.REPAIR_RULE]
    repairs = copy.deepcopy(doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["repairs"])
    assert stored_finding and doc["stateValidationSummary"]["rejectedRepairs"] == ["S03_WARNING"]
    stored, n = [], 0
    for answer in ("restage", "keep_inherited"):
        for item in [i for i in doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]
                     if i["open"] or answer == "keep_inherited"]:
            latest = rs.answer_tips(stored).get(item["id"])
            n += 1
            record, fields = _answer(doc, run, stored, item, answer, at=f"2026-11-16T10:00:{n:02d}+00:00",
                                     supersedes=(latest or {}).get("answerId"))
            doc, stored = _after(doc, fields), [*stored, record]
            s03 = doc["sceneGraphs"]["S03_WARNING"]
            assert [f for f in s03["stateValidation"]["findings"] if f["rule"] == rs.REPAIR_RULE] == stored_finding
            assert s03["stateValidation"]["repairs"] == repairs
    # K-3: every ordinary item answered: accepted, the finding kept as audit, listed, and no code of its own.
    assert doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["status"] == "accepted"
    assert doc["stateValidationSummary"]["rejectedRepairs"] == ["S03_WARNING"]
    assert not any("S03_WARNING" in c for c in doc["checkErrors"])


@pytest.mark.asyncio
async def test_a_stale_answer_stays_listed_and_its_item_open():
    doc, run = await _staged()
    one, two = _open(doc)[:2]
    stale = {**_answer(doc, run, [], one)[0], "directionDigest": "an-older-direction"}
    replayed = rs.replay(doc["sceneGraphs"], doc["stateChain"], rs.script_beats(run["script"]), answers=[stale],
                         digest="dd")
    doc = {**doc, "sceneGraphs": replayed["records"], "checkErrors": rs.check_errors(doc["checkErrors"],
                                                                                      replayed["records"]),
           "stateValidationSummary": rs.summary(replayed["records"], replayed["staleAnswers"])}
    record, fields = _answer(doc, run, [stale], two, at="2026-11-16T10:00:09+00:00")
    now = _after(doc, fields)
    entry = {"sceneId": "S03_WARNING", "itemId": one["id"], "answerId": stale["answerId"]}
    assert now["stateValidationSummary"]["staleAnswers"] == [entry]
    items = {i["id"]: i for i in now["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]}
    assert items[one["id"]]["open"] is True and items[two["id"]]["open"] is False
    assert any(c.startswith("STATE_REVIEW:S03_WARNING:") for c in now["checkErrors"])


# --- the route and its transaction (in-memory Firestore) ----------------------------------------------------------------


class _Snap:
    def __init__(self, path, data):
        self.id, self.exists, self._data = path[-1], data is not None, data

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Query:
    def __init__(self, db, path, where=None, limit=None):
        self.db, self.path, self._where, self._limit = db, path, where, limit

    def where(self, field, op, value):
        assert op == ">"
        return _Query(self.db, self.path, (field, value), self._limit)

    def select(self, fields):
        return self

    def limit(self, n):
        return _Query(self.db, self.path, self._where, n)

    async def get(self, transaction=None):
        if transaction is not None:
            transaction.reads.append(("query", self.path, self._where))
        found = [_Snap(p, d) for p, d in sorted(self.db.docs.items()) if p[:-1] == self.path]
        if self._where:
            field, value = self._where
            found = [x for x in found if x._data.get(field) is not None and x._data[field] > value]
        return found[: self._limit] if self._limit else found


class _Col(_Query):
    def document(self, doc_id):
        return _Ref(self.db, (*self.path, doc_id))


class _Ref:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def collection(self, name):
        return _Col(self.db, (*self.path, name))

    async def get(self, transaction=None):
        if transaction is not None:
            transaction.reads.append(("doc", self.path))
        return _Snap(self.path, self.db.docs.get(self.path))

    async def update(self, fields):
        self.db.docs[self.path] = {**self.db.docs[self.path], **copy.deepcopy(fields)}


class _Txn:
    def __init__(self, db):
        self.db, self.reads, self.writes = db, [], []

    def create(self, ref, data):
        self.writes.append(("create", ref.path, copy.deepcopy(data)))

    def update(self, ref, fields):
        self.writes.append(("update", ref.path, copy.deepcopy(fields)))

    def commit(self):
        for kind, path, data in self.writes:
            if kind == "create":
                assert path not in self.db.docs, "create-only"
                self.db.docs[path] = data
            else:
                self.db.docs[path] = {**self.db.docs[path], **data}


class _DB:
    def __init__(self):
        self.docs, self.transactions = {}, []

    def collection(self, name):
        return _Col(self, (name,))

    def transaction(self):
        self.transactions.append(_Txn(self))
        return self.transactions[-1]


RUN = ("projects", "p", "rc3Runs", "r")
DIRECTION = (*RUN, "directions", "d")
ANSWERS = (*DIRECTION, "stateAnswers")


@pytest.fixture
def app_env(monkeypatch):
    def transactional(fn):
        async def run(transaction):
            result = await fn(transaction)
            transaction.commit()  # reached only when nothing raised: all or nothing
            return result
        return run

    monkeypatch.setattr(fs.firestore, "async_transactional", transactional)
    db = _DB()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    for name in ("rc3_constrained_staging_v4_enabled", "rc3_workflow_contract_enabled"):
        monkeypatch.setattr(route.get_settings(), name, True)

    async def get_project(project_id):
        return {"ownerId": "owner-1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    return SimpleNamespace(db=db, service=service)


async def _store(app_env, staged):
    doc, run = staged
    app_env.db.docs[RUN] = copy.deepcopy(run)
    app_env.db.docs[DIRECTION] = copy.deepcopy(doc)
    return doc


def _request(item, answer="keep_inherited", supersedes=None, reason=REASON):
    return route.Rc3StateReviewAnswerRequest(project_id="p", run_id="r", direction_id="d", direction_digest="dd",
                                             scene_id="S03_WARNING", item_id=item["id"], answer=answer, reason=reason,
                                             supersedes=supersedes)


def _stored_answers(db):
    return [d for p, d in db.docs.items() if p[:-1] == ANSWERS]


@pytest.mark.asyncio
async def test_the_endpoint_exists_only_where_the_v4_path_is_on(app_env, monkeypatch):
    doc = await _store(app_env, await _staged())
    monkeypatch.setattr(route.get_settings(), "rc3_constrained_staging_v4_enabled", False)
    with pytest.raises(HTTPException) as refused:
        await route.answer_rc3_state_review(_request(_open(doc)[0]), OWNER)
    assert refused.value.status_code == 404 and app_env.db.transactions == []


@pytest.mark.parametrize("user", [SimpleNamespace(uid="someone-else", role="user"),
                                  SimpleNamespace(uid="someone-else", role="admin")])
@pytest.mark.asyncio
async def test_only_the_owner_answers_an_admin_included(app_env, user):
    doc = await _store(app_env, await _staged())
    before = copy.deepcopy(app_env.db.docs)
    with pytest.raises(HTTPException) as refused:
        await route.answer_rc3_state_review(_request(_open(doc)[0]), user)
    assert refused.value.status_code == 403 and app_env.db.docs == before


@pytest.mark.asyncio
async def test_an_answer_is_one_atomic_write_read_inside_its_transaction(app_env):
    doc = await _store(app_env, await _staged())
    item = _open(doc)[0]
    out = await route.answer_rc3_state_review(_request(item), OWNER)
    answers = _stored_answers(app_env.db)
    assert answers == [out["answer"]] and out["answer"]["by"] == {"uid": "owner-1", "role": "owner"}
    assert (*ANSWERS, out["answer"]["answerId"]) in app_env.db.docs  # stateAnswers/{answerId}
    stored = app_env.db.docs[DIRECTION]
    assert stored["checkErrors"] == out["checkErrors"] and stored["stateValidationSummary"] == out[
        "stateValidationSummary"]
    assert out["item"]["id"] == item["id"] and out["item"]["open"] is False and out["sceneStatus"] == "review"
    reads = app_env.db.transactions[0].reads
    assert ("doc", DIRECTION) in reads and ("doc", RUN) in reads
    assert ("query", ANSWERS, None) in reads  # the stored answers, read inside the transaction
    assert ("query", (*RUN, "directions"), ("createdAt", T0)) in reads  # a newer direction of the run


@pytest.mark.parametrize("failure", ["refused", "mismatch", "exception"])
@pytest.mark.asyncio
async def test_a_refused_or_failed_answer_writes_nothing(app_env, monkeypatch, failure):
    doc = await _store(app_env, await _staged())
    item = _open(doc)[0]
    request = _request(item, "accept_staged" if failure == "refused" else "keep_inherited")
    if failure == "mismatch":
        app_env.db.docs[DIRECTION]["checkErrors"] = []
    if failure == "exception":
        def broken(*a, **k):
            raise RuntimeError("the re-evaluation failed")
        monkeypatch.setattr(rs, "replay", broken)
    before = copy.deepcopy(app_env.db.docs)
    with pytest.raises((HTTPException, RuntimeError)) as raised:
        await route.answer_rc3_state_review(request, OWNER)
    if failure == "refused":
        assert raised.value.status_code == 422 and raised.value.detail["code"] == "answer_not_supported"
    elif failure == "mismatch":
        assert raised.value.status_code == 409 and raised.value.detail["code"] == "state_mismatch"
    else:
        assert isinstance(raised.value, RuntimeError)  # a 500 from FastAPI; the transaction never commits
    assert app_env.db.docs == before and _stored_answers(app_env.db) == []


@pytest.mark.parametrize(("sibling", "refused"), [(timedelta(seconds=5), True), (-timedelta(seconds=5), False),
                                                   (None, True)])
@pytest.mark.asyncio
async def test_a_newer_direction_of_the_run_replaces_this_one(app_env, sibling, refused):
    doc = await _store(app_env, await _staged())
    if sibling is None:
        del app_env.db.docs[DIRECTION]["createdAt"]  # no creation time: no proof that nothing newer exists
    else:
        app_env.db.docs[(*RUN, "directions", "d2")] = {"status": "running", "createdAt": T0 + sibling}
    request = _request(_open(doc)[0])
    if refused:
        with pytest.raises(HTTPException) as raised:
            await route.answer_rc3_state_review(request, OWNER)
        assert raised.value.status_code == 409 and raised.value.detail["code"] == "direction_replaced"
        assert _stored_answers(app_env.db) == []
    else:
        await route.answer_rc3_state_review(request, OWNER)
        assert len(_stored_answers(app_env.db)) == 1


@pytest.mark.asyncio
async def test_two_answers_from_the_same_view_conflict(app_env):
    doc = await _store(app_env, await _staged())
    item = _open(doc)[0]
    await route.answer_rc3_state_review(_request(item, "restage"), OWNER)
    with pytest.raises(HTTPException) as raised:  # the second tab still saw no answer
        await route.answer_rc3_state_review(_request(item, "keep_inherited"), OWNER)
    assert raised.value.status_code == 409 and raised.value.detail["code"] == "answer_changed"
    assert len(_stored_answers(app_env.db)) == 1
    first = _stored_answers(app_env.db)[0]
    out = await route.answer_rc3_state_review(_request(item, "keep_inherited", supersedes=first["answerId"]), OWNER)
    assert out["answer"]["supersedes"] == first["answerId"] and len(_stored_answers(app_env.db)) == 2


@pytest.mark.asyncio
async def test_answers_then_approval_and_no_answer_after_it(app_env):
    doc = await _store(app_env, await _staged())
    for item in _open(doc):
        await route.answer_rc3_state_review(_request(item), OWNER)
    assert app_env.db.docs[DIRECTION]["checkErrors"] == []
    approval = await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
        project_id="p", run_id="r", direction_id="d", direction_digest="dd"), OWNER)
    assert approval["approval"]["override"] is None
    count = len(_stored_answers(app_env.db))
    with pytest.raises(HTTPException) as raised:
        await route.answer_rc3_state_review(_request(_open(doc)[0], "restage", supersedes=rs.answer_tips(
            _stored_answers(app_env.db))[_open(doc)[0]["id"]]["answerId"]), OWNER)
    assert raised.value.status_code == 409 and raised.value.detail["code"] == "direction_approved"
    assert len(_stored_answers(app_env.db)) == count


@pytest.mark.asyncio
async def test_a_v1_direction_has_no_state_review(app_env):
    doc = await _store(app_env, await _staged())
    del app_env.db.docs[DIRECTION]["stateValidationSummary"]
    with pytest.raises(HTTPException) as raised:
        await route.answer_rc3_state_review(_request(_open(doc)[0]), OWNER)
    assert raised.value.status_code == 409 and raised.value.detail["code"] == "not_v4"

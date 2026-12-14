"""#1120: frame approval with reasons, and the doubles-only lookup the gate and the page share.

Synthetic docs on fake stores; no provider and no Firestore.
"""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_approvals
from app.core import rc3_video
from app.services import rc3_places as places
from app.services.firestore import Rc3RunService
from tests.test_cd109_keyframe_acceptance import _frame as _sb_frame
from tests.test_cd109_keyframe_acceptance import _storyboard

# --- the doubles-only lookup (D16, R10) -----------------------------------------------------------------------------


def _check(ref, people, doubled=True):
    return {"imageRef": ref, "people": people, "duplicates": [{"element": "window"}] if doubled else [],
            "status": "fail"}


class Query:
    def __init__(self, checks, asked, wanted=None):
        self.checks, self.asked, self.wanted = checks, asked, wanted

    def where(self, *, filter):
        assert (filter.field_path, filter.op_string) == ("imageRef", "in")
        self.asked.append(list(filter.value))
        return Query(self.checks, self.asked, filter.value)

    async def get(self):
        return [SimpleNamespace(to_dict=lambda c=c: dict(c)) for c in self.checks if c["imageRef"] in self.wanted]


class Checks(Rc3RunService):
    """The real query method over a fake collection."""

    def __init__(self, *checks, error=None):
        self.checks, self.asked, self.error = checks, [], error

    def _people_checks(self, project_id):
        if self.error:
            raise self.error
        return Query(self.checks, self.asked)


def _frame(*refs, check="fail"):
    return {"envTrace": {"backgrounds": [{"picture": {"imageRef": r, "peopleCheck": check}} for r in refs]}}


@pytest.fixture
def warn(monkeypatch):
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: True)


@pytest.mark.asyncio
async def test_an_image_is_doubles_only_when_every_check_of_it_found_no_people(warn):
    runs = Checks(_check("a", 0), _check("a", 0), _check("b", 0), _check("b", 3))
    found = await places.doubles_only_images(runs, "p", [_frame("a"), _frame("b", "c")])
    assert found == {"a"}  # b has people in one check; c has no check


@pytest.mark.asyncio
async def test_two_frames_on_one_image_make_one_query(warn):
    runs = Checks(_check("a", 0))
    assert await places.doubles_only_images(runs, "p", [_frame("a"), _frame("a")]) == {"a"}
    assert runs.asked == [["a"]]


@pytest.mark.asyncio
async def test_31_images_make_two_queries(warn):
    refs = [f"i{n}" for n in range(31)]
    runs = Checks(*[_check(r, 0) for r in refs])
    assert await places.doubles_only_images(runs, "p", [_frame(*refs)]) == set(refs)
    assert [len(chunk) for chunk in runs.asked] == [30, 1]


@pytest.mark.asyncio
async def test_a_read_error_keeps_every_reason(warn):
    assert await places.doubles_only_images(Checks(error=RuntimeError("down")), "p", [_frame("a")]) == frozenset()


@pytest.mark.asyncio
async def test_nothing_is_read_when_nothing_failed_or_the_gate_is_off(monkeypatch):
    runs = Checks(error=AssertionError("read"))
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: True)
    assert await places.doubles_only_images(runs, "p", [_frame("a", check="pass"), {}, {"envTrace": None}]) == set()
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: False)
    assert await places.doubles_only_images(runs, "p", [_frame("a")]) == set()


# --- the gate reads the same set (R2, R10) --------------------------------------------------------------------------


@pytest.mark.parametrize("acknowledged, doubles_only, admitted", [
    ([], frozenset(), False),
    ([], frozenset({"a"}), True),
    (["BACKGROUND_PEOPLE_CHECK_FAILED"], frozenset(), True),
])
def test_frame_approved_holds_a_review_reason_until_it_is_acknowledged(monkeypatch, acknowledged, doubles_only,
                                                                       admitted):
    monkeypatch.setattr(rc3_video, "_acceptance_gate", lambda: (True, False))
    monkeypatch.setattr(rc3_video, "_warn_gate", lambda: True)
    monkeypatch.setattr(rc3_video, "_director_approved", lambda *args: True)
    frame = {**_frame("a"), "status": "done", "imageKey": "k1"}
    frame["envTrace"]["warnings"] = ["BACKGROUND_PEOPLE_CHECK_FAILED"]
    frame["approval"] = {"imageKey": "k1", "acknowledgedReasons": acknowledged}
    assert rc3_video.frame_approved(frame, {}, doubles_only=doubles_only) is admitted


# --- the routes (D4, D7; R4-R6, R10) --------------------------------------------------------------------------------

OWNER = SimpleNamespace(uid="owner", role="user", name="PD", email=None)
STRANGER = SimpleNamespace(uid="other", role="user", name="X", email=None)
CROWD = {"level": "hard", "findings": [{"id": "q1", "kind": "crowd", "severity": "hard", "seen": "10", "expected": "2"}],
         "asked": 1, "unanswered": 0, "error": None}
PEOPLE = {"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"],
          "backgrounds": [{"picture": {"imageRef": "cafe", "peopleCheck": "fail"}}]}


class Snapshot:
    def __init__(self, doc):
        self.exists, self.doc = doc is not None, doc

    def to_dict(self):
        return copy.deepcopy(self.doc)


class Ref:
    def __init__(self, docs, key):
        self.docs, self.key = docs, key

    async def get(self, transaction=None):
        return Snapshot(self.docs.get(self.key))


class Store(Checks):
    """The real ``approve_frames`` and query over fake docs: one storyboard and its frames."""

    def __init__(self, *frames, checks=(), shots=None):
        super().__init__(*checks)
        self.docs = {f["shotId"]: f for f in frames}
        self.docs[None] = _storyboard(shots or [f["shotId"] for f in frames])
        self.db = SimpleNamespace(transaction=lambda: SimpleNamespace(
            update=lambda ref, fields: ref.docs[ref.key].update(fields)))

    def _storyboard_ref(self, *args):
        return Ref(self.docs, None)

    def _frame_ref(self, *args):
        return Ref(self.docs, args[-1])

    async def get_storyboard(self, *args):
        return copy.deepcopy(self.docs[None])

    async def list_frames(self, *args):
        return [copy.deepcopy(d) for shot, d in self.docs.items() if shot is not None]

    async def get_direction(self, *args):
        return {"assetSources": {}}

    async def get_project(self, project_id):
        return {"ownerId": OWNER.uid}


@pytest.fixture
def switches(monkeypatch):
    settings = rc3_approvals.get_settings()
    for name in ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled",
                 "rc3_keyframe_gate_warn_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "rc3_visual_qa_enabled", False)
    monkeypatch.setattr("app.services.firestore.firestore.async_transactional", lambda f: f)
    return settings


def _use(monkeypatch, store):
    monkeypatch.setattr(rc3_approvals, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: store)
    return store


IDS = {"project_id": "p", "run_id": "r", "direction_id": "d", "storyboard_id": "s"}


async def _reasons(user=OWNER):
    answer = await rc3_approvals.read_rc3_frame_reasons(rc3_approvals.Rc3FrameReasonsRequest(**IDS), user)
    return {f["shotId"]: f for f in answer["frames"]}


async def _approve(*frames, user=OWNER):
    body = rc3_approvals.Rc3FrameApprovalRequest(
        **IDS, approver_name="PD Kim",
        frames=[{"shot_id": shot, "image_key": key, "seen": seen} for shot, key, seen in frames])
    return await rc3_approvals.approve_rc3_frames(body, user)


async def _refused_approval(*frames, **kwargs):
    with pytest.raises(HTTPException) as exc:
        await _approve(*frames, **kwargs)
    return exc.value.status_code, exc.value.detail


@pytest.mark.asyncio
async def test_approving_what_was_seen_writes_the_acknowledgement_and_admits_the_frame(switches, monkeypatch, caplog):
    store = _use(monkeypatch, Store(_sb_frame("A", visualQa=CROWD)))
    assert not rc3_video.frame_approved(store.docs["A"], store.docs[None])
    with caplog.at_level("INFO"):
        await _approve(("A", "k1", ["VISUAL_QA_HARD_FINDING"]))
    approval = store.docs["A"]["approval"]
    assert approval["via"] == "server" and approval["imageKey"] == "k1" and approval["storyboardDigest"] == "d1"
    assert approval["approvedBy"] == {"id": "owner", "name": "PD Kim"} and approval["approvedAt"]
    assert approval["acknowledgedReasons"] == ["VISUAL_QA_HARD_FINDING"]
    assert [(r["code"], r["kind"]) for r in approval["reasonsAtApproval"]] == [("VISUAL_QA_HARD_FINDING", "crowd")]
    assert rc3_video.frame_approved(store.docs["A"], store.docs[None])
    assert "[RC3-FRAME-ACK] p A ['VISUAL_QA_HARD_FINDING']" in caplog.text


@pytest.mark.asyncio
async def test_a_code_the_page_had_not_seen_writes_nothing(switches, monkeypatch):
    store = _use(monkeypatch, Store(_sb_frame("A", visualQa=CROWD, envTrace=PEOPLE)))
    before = copy.deepcopy(store.docs["A"])
    status, detail = await _refused_approval(("A", "k1", ["VISUAL_QA_HARD_FINDING"]))
    assert status == 409 and detail["code"] == "reasons_changed"
    assert [(f["shotId"], [r["code"] for r in f["reasons"]]) for f in detail["frames"]] == [
        ("A", ["VISUAL_QA_HARD_FINDING", "BACKGROUND_PEOPLE_CHECK_FAILED"])]
    assert store.docs["A"] == before


@pytest.mark.asyncio
async def test_a_later_approval_of_the_same_picture_keeps_what_was_accepted(switches, monkeypatch):
    accepted = {"imageKey": "k1", "acknowledgedReasons": ["VISUAL_QA_HARD_FINDING"]}
    store = _use(monkeypatch, Store(_sb_frame("A", visualQa=CROWD, envTrace=PEOPLE, approval=accepted)))
    shown = [r["code"] for r in (await _reasons())["A"]["reasons"]]
    assert shown == ["BACKGROUND_PEOPLE_CHECK_FAILED"]
    await _approve(("A", "k1", shown))
    assert store.docs["A"]["approval"]["acknowledgedReasons"] == [
        "VISUAL_QA_HARD_FINDING", "BACKGROUND_PEOPLE_CHECK_FAILED"]


@pytest.mark.asyncio
async def test_what_was_accepted_of_an_earlier_picture_does_not_hide_the_new_ones_reasons(switches, monkeypatch):
    old = {"imageKey": "k0", "acknowledgedReasons": ["VISUAL_QA_HARD_FINDING"]}
    _use(monkeypatch, Store(_sb_frame("A", visualQa=CROWD, approval=old)))
    shot = (await _reasons())["A"]
    assert [r["code"] for r in shot["reasons"]] == ["VISUAL_QA_HARD_FINDING"] and shot["acknowledged"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, status, code", [
    (("A", "old-key", []), 409, "approval_refused"),
    (("Z", "k1", []), 404, "not_found"),
    (("B", "k1", []), 409, "approval_refused"),  # a failed draw: a fact, never accepted
    (("C", "k1", []), 409, "approval_refused"),  # drawn from earlier text
])
async def test_one_refused_frame_writes_none(switches, monkeypatch, asked, status, code):
    store = _use(monkeypatch, Store(
        _sb_frame("A"), _sb_frame("B", error="provider refused"), _sb_frame("C", prompt="old text")))
    store.docs["D"] = _sb_frame("D")
    store.docs[None] = _storyboard(["A", "B", "C", "D"])
    before = copy.deepcopy(store.docs)
    got_status, detail = await _refused_approval(("D", "k1", []), asked)
    assert (got_status, detail["code"]) == (status, code) and store.docs == before


@pytest.mark.asyncio
async def test_only_the_owner_or_an_admin_approves_or_reads(switches, monkeypatch):
    _use(monkeypatch, Store(_sb_frame("A")))
    assert (await _refused_approval(("A", "k1", []), user=STRANGER))[0] == 403
    with pytest.raises(HTTPException) as exc:
        await _reasons(STRANGER)
    assert exc.value.status_code == 403
    await _approve(("A", "k1", []), user=SimpleNamespace(uid="a", role="admin", name="Admin", email=None))


@pytest.mark.asyncio
async def test_both_routes_are_not_there_with_warn_off(switches, monkeypatch):
    _use(monkeypatch, Store(_sb_frame("A")))
    monkeypatch.setattr(switches, "rc3_keyframe_gate_warn_enabled", False)
    for call in (_reasons(), _approve(("A", "k1", []))):
        with pytest.raises(HTTPException) as exc:
            await call
        assert (exc.value.status_code, exc.value.detail["code"]) == (404, "not_enabled")


@pytest.mark.asyncio
async def test_the_page_and_the_video_plan_give_the_same_reasons(switches, monkeypatch):
    frames = [_sb_frame("A", envTrace=PEOPLE),  # drawn on the doubles-only cafe picture
              _sb_frame("B", visualQa=CROWD, envTrace=PEOPLE),
              _sb_frame("C", error="provider refused")]
    store = _use(monkeypatch, Store(*frames, checks=[_check("cafe", 0)], shots=["A", "B", "C", "D"]))
    page = await _reasons()
    doubles_only = await places.doubles_only_images(store, "p", frames)
    assert doubles_only == {"cafe"}
    gate = rc3_video.storyboard_not_ready(store.docs[None], frames, {}, doubles_only=doubles_only)
    refused = {s["shotId"]: [r["code"] for r in s["reasons"] if r["code"] != "NOT_APPROVED"] for s in gate}
    shown = {shot: [r["code"] for r in f["reasons"]] for shot, f in page.items() if f["reasons"]}
    assert shown == {shot: codes for shot, codes in refused.items() if codes}
    assert shown == {"B": ["VISUAL_QA_HARD_FINDING"], "C": ["KEYFRAME_DRAW_ERROR"], "D": ["KEYFRAME_NOT_DRAWN"]}
    assert page["A"]["status"] == "passed" and page["C"]["status"] == "failed"

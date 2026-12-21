"""#1105 step 5: the final approval routes (R3-R7, spec §6).

Proved: each refusal answers with its code, in spec order; a non-decider gets 403; an admin approves another's cut;
a cut job without ``rc3_cut_clips`` is ``cut_draws_unknown``; the reason rule (D9) and ``reasonFrom``; the two-part
sequence of D12 on the real service writes; withdraw clears ``finalVideoUrl`` and refuses ``no_approval``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.models.job import JobType
from app.services import rc3_final_approval_inputs as inputs
from tests.test_rc3_final_approval_service import service as make_service

CUT_AT = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)
OWNER = SimpleNamespace(uid="u1", role="user", name="Rafi")
ADMIN = SimpleNamespace(uid="admin", role="admin", name="Boss")
STRANGER = SimpleNamespace(uid="u9", role="user", name="X")


def reading(**over):
    now = {
        "cut": {"exists": True, "status": "completed", "videoKey": "k0"},
        "sourceCurrent": True,
        "script": {"digest": "S", "approved": True},
        "direction": {"digest": "D", "approved": True, "current": True},
        "storyboard": {"digest": "B", "current": True},
        "frames": {"a": {"imageKey": "img-a", "approved": True}},
        "clips": {"a": {"drawKeys": ["v-a"], "drawnAt": None}},
    }
    base = dict(
        run={"views": {"scriptDigest": "S"}, "approval": {"scriptDigest": "S"}, "source": {"partIndex": 0}},
        direction={"directionDigest": "D", "approval": {"directionDigest": "D"}},
        storyboard={}, plan={}, cut={}, frames={}, clips={}, source="current", changed_sheets=[], plan_current=True,
        storyboard_approved_all=True, left_out=[], stale_shots=[], now=now,
        pins=[
            {"kind": "script", "id": "r", "pin": "S"}, {"kind": "direction", "id": "d", "pin": "D"},
            {"kind": "storyboard", "id": "s", "pin": "B"}, {"kind": "frame", "id": "a", "pin": "img-a"},
            {"kind": "draw", "id": "a", "pin": "v-a"},
        ],
    )
    base.update(over)
    return inputs.ChainReading(**base)


class Queue:
    def __init__(self, job):
        self.job = job

    async def get_job(self, job_id):
        return self.job


class Runs:
    """Real final-approval writes (Bible fake Firestore); the chain reads are stubbed."""

    def __init__(self, svc, cut):
        self.svc, self._cut = svc, cut

    def __getattr__(self, name):
        return getattr(self.svc, name)

    async def get_cut(self, *a):
        return self._cut

    async def get_run(self, *a):
        return {"source": {}}


def job(**over):
    base = dict(type=JobType.RC3_CUT, project_id="p1", rc3_run_id="r", rc3_direction_id="d", rc3_storyboard_id="s",
                rc3_plan_id="pl", rc3_cut_clips=[{"shot_id": "a", "video_key": "v-a"}])
    base.update(over)
    return SimpleNamespace(**base)


def cut(**over):
    base = {"status": "completed", "videoKey": "k0", "videoUrl": "https://x/0.mp4", "durationSec": 12,
            "createdAt": CUT_AT, "manifest": {"verdict": "pass"}}
    base.update(over)
    return base


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(job=job(), cut=cut(), reading=reading(), count=1, project={"ownerId": "u1"})
    svc, db = make_service()
    state.svc, state.db = svc, db

    async def project(project_id):
        return state.project

    async def count(project_id):
        return state.count

    async def read_chain(*a, **k):
        return state.reading

    async def source_current(project_id, run):
        return "current"

    monkeypatch.setattr(route, "get_job_queue_service", lambda: Queue(state.job))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Runs(svc, state.cut))
    monkeypatch.setattr(svc, "get_project", project, raising=False)
    monkeypatch.setattr("app.api.rc3_access.get_rc3_run_service", lambda: SimpleNamespace(get_project=project))
    async def access_ok(project_id, user):
        return None

    # The project-access rule is tested on its own (test_p0_4e_*); the decider rule runs for real here.
    monkeypatch.setattr(route, "require_project_access", access_ok)
    monkeypatch.setattr(inputs, "part_count", count)
    monkeypatch.setattr(inputs, "read_chain", read_chain)
    monkeypatch.setattr(inputs, "source_current", source_current)
    return state


def approve(user=OWNER, **body):
    req = route.Rc3FinalApprovalRequest(project_id="p1", cut_job_id="c1", **body)
    return asyncio.run(route.approve_rc3_final(req, user))


def refused(code, user=OWNER, **body):
    with pytest.raises(HTTPException) as caught:
        approve(user, **body)
    assert caught.value.detail["code"] == code
    return caught.value


def test_approves_and_writes_the_record(world):
    record = approve(approver_name="Rafi")["record"]
    assert record["kind"] == "approve" and record["partIndex"] == 0
    assert record["cut"]["cutId"] == "c1" and record["cut"]["videoKey"] == "k0"
    assert record["approvedBy"] == {"id": "u1", "name": "Rafi"}
    assert record["codes"] == [] and record["reason"] is None
    assert len(record["pinsHash"]) == 64
    # one part, now complete: the project's video is this cut
    assert world.db.docs["projects/p1"]["finalVideoUrl"] == "https://x/0.mp4"


def test_non_decider_gets_403_and_admin_may_approve_anothers_cut(world):
    with pytest.raises(HTTPException) as caught:
        approve(STRANGER)
    assert caught.value.status_code == 403
    assert approve(ADMIN)["record"]["approvedBy"]["id"] == "admin"


def test_job_missing_404_and_wrong_type_400(world):
    world.job = None
    with pytest.raises(HTTPException) as caught:
        approve()
    assert caught.value.status_code == 404
    world.job = job(type=JobType.VIDEO)
    with pytest.raises(HTTPException) as caught:
        approve()
    assert caught.value.status_code == 400


@pytest.mark.parametrize("over", [{"status": "failed"}, {"videoUrl": None}, {"manifest": {"verdict": "blocked"}},
                                  {"manifest": None, "error": {"code": "X"}}])
def test_cut_not_deliverable(world, over):
    world.cut = cut(**over)
    assert refused("cut_not_deliverable").status_code == 409


def test_blocked_with_override_reason_is_deliverable(world):
    world.cut = cut(manifest={"verdict": "blocked", "override": {"reason": "PD accepted the cut"}})
    assert approve()["record"]["kind"] == "approve"


def test_cut_without_draws_fails_closed(world):
    world.job = job(rc3_cut_clips=None)
    refused("cut_draws_unknown")


def test_chain_refusals_in_order(world):
    r = world.reading
    r.run = {**r.run, "approval": None}
    r.source = "outdated"
    r.direction = {"directionDigest": "D"}
    r.changed_sheets = ["x"]
    r.storyboard_approved_all = False
    r.plan_current = False
    refused("script_not_approved")
    r.run = {**r.run, "approval": {"scriptDigest": "S"}}
    refused("script_source_outdated")
    r.source = "current"
    refused("direction_not_approved")
    r.direction = {"directionDigest": "D", "approval": {"directionDigest": "D"}}
    r.run = {**r.run, "views": {"scriptDigest": "S"}}
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(route.rc3_script, "direction_is_current", lambda run, direction: False)
        refused("script_changed")
        monkey.setattr(route.rc3_script, "direction_is_current", lambda run, direction: True)
        assert refused("sheets_changed").detail["sheets"] == ["x"]
        r.changed_sheets = []
        monkey.setattr(route.rc3_direction, "storyboard_is_current", lambda d, s: True)
        refused("storyboard_not_approved")
        r.storyboard_approved_all = True
        refused("storyboard_changed")
    finally:
        monkey.undo()


def test_inputs_changed_names_the_changes(world):
    world.reading.now["clips"]["a"]["drawnAt"] = "2026-12-11T02:00:00+00:00"
    error = refused("inputs_changed")
    assert error.detail["changes"] == [{"kind": "shot", "id": "a"}]


def test_left_out_needs_a_reason_unless_accept_covers_it(world):
    world.reading.left_out = ["b"]
    assert refused("reason_required").detail["errors"] == ["shots_left_out"]
    assert approve(reason="the shot was dropped on purpose")["record"]["reasonFrom"] == "approval"
    world.cut = cut(manifest={"verdict": "blocked", "override": {"reason": "accepted for the left out shot", "codes": ["DIALOGUE_LEFT_OUT"]}})
    record = approve()["record"]
    assert (record["reason"], record["reasonFrom"], record["codes"]) == ("accepted for the left out shot", "accept", ["shots_left_out"])


def test_stale_clips_always_need_a_reason(world):
    world.reading.stale_shots = ["a"]
    world.cut = cut(manifest={"verdict": "blocked", "override": {"reason": "accepted for the left out shot", "codes": ["DIALOGUE_LEFT_OUT"]}})
    assert refused("reason_required").detail["errors"] == ["clips_stale"]


def test_two_parts_complete_the_set_and_withdraw_clears_it(world):
    world.count = 2
    world.db.docs["projects/p1"].pop("finalVideoUrl")
    approve()
    assert "finalVideoUrl" not in world.db.docs["projects/p1"]
    world.reading.run = {**world.reading.run, "source": {"partIndex": 1}}
    world.cut = cut(videoUrl="https://x/1.mp4", videoKey="k1")
    world.reading.now["cut"]["videoKey"] = "k1"
    approve()
    assert world.db.docs["projects/p1"]["finalVideoUrl"] == "https://x/0.mp4"
    w = asyncio.run(route.withdraw_rc3_final(route.Rc3FinalWithdrawRequest(project_id="p1", part_index=1), OWNER))
    assert w["record"]["kind"] == "withdraw"
    assert "finalVideoUrl" not in world.db.docs["projects/p1"]
    with pytest.raises(HTTPException) as caught:
        asyncio.run(route.withdraw_rc3_final(route.Rc3FinalWithdrawRequest(project_id="p1", part_index=1), OWNER))
    assert (caught.value.status_code, caught.value.detail["code"]) == (409, "no_approval")


def test_withdraw_by_a_stranger_is_403(world):
    with pytest.raises(HTTPException) as caught:
        asyncio.run(route.withdraw_rc3_final(route.Rc3FinalWithdrawRequest(project_id="p1", part_index=0), STRANGER))
    assert caught.value.status_code == 403

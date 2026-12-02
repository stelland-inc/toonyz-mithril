"""RC4 SA-P4 P4-D-2: approving a v4 direction.

Owner decisions: K-2 / D-6 (``STATE_REVIEW`` may be approved "as is" with a reason; ``STATE_UNVERIFIED``,
``STAGING_FAILED`` and ``state_unavailable`` only by a re-run, never by an override) and K-7 (a v4 direction is approved
strictly, by its owner or an admin, and the storyboard checks it, whatever the workflow-contract setting is now). A v1
direction keeps today's rule. Offline and $0."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_approvals as route
from app.core import rc3_workflow as wf
from app.services.firestore import Rc3StoryboardRefused
from tests.test_rc3_storyboard_route import REQUEST, _direction_doc, _FakeRuns, _service

APPROVER = {"id": "owner-1", "name": "Owner"}
REASON = "accept the staged direction as it is"
SUMMARY = {"status": "review", "reviewScenes": ["S1"], "unstagedScenes": [], "rejectedRepairs": [], "staleAnswers": []}
REVIEW = "STATE_REVIEW:S1:ZONE_UNMAPPED"


def _v4(errors, **extra):
    return {"status": "ready", "direction": {"shots": []}, "directionDigest": "d1", "checkErrors": list(errors),
            "stateValidationSummary": dict(SUMMARY), **extra}


def test_the_state_codes_have_their_decided_repair_paths():
    assert wf.repairs_for(REVIEW) == (wf.OVERRIDE, wf.RERUN) and wf.overridable(REVIEW)
    for code in ("STATE_UNVERIFIED:S1", "STAGING_FAILED:S1", "state_unavailable:shotStates"):
        assert wf.repairs_for(code) == (wf.RERUN,) and not wf.overridable(code), code


@pytest.mark.parametrize("strict", [True, False])
def test_a_v4_direction_is_approved_strictly_whatever_the_setting(strict):
    doc = _v4([REVIEW])
    with pytest.raises(wf.ApprovalRefusedError) as refused:
        wf.approve_direction(doc, "d1", APPROVER, strict=strict, script_current=True)
    assert refused.value.code == "override_reason_required" and refused.value.errors == [REVIEW]
    approval = wf.approve_direction(doc, "d1", APPROVER, strict=strict, script_current=True, reason=REASON)
    assert approval["override"] == {"codes": [REVIEW], "reason": REASON}  # "accept as is" (D3), recorded
    assert approval["checkErrorsAtApproval"] == [REVIEW]
    assert wf.approval_is_clean({**doc, "approval": approval})
    clean = wf.approve_direction(_v4([]), "d1", APPROVER, strict=strict, script_current=True)  # every item answered
    assert clean["override"] is None


@pytest.mark.parametrize("blocking", ["STATE_UNVERIFIED:S1", "STAGING_FAILED:S1", "state_unavailable:shotStates"])
@pytest.mark.parametrize("strict", [True, False])
def test_an_unverified_or_unstaged_scene_is_never_approved_by_an_override(strict, blocking):
    doc = _v4([REVIEW, blocking])
    with pytest.raises(wf.ApprovalRefusedError) as refused:
        wf.approve_direction(doc, "d1", APPROVER, strict=strict, script_current=True, reason=REASON)
    assert refused.value.code == "check_errors" and blocking in str(refused.value)


def test_a_v1_direction_keeps_today_s_rule():
    v1 = {k: v for k, v in _v4([REVIEW, "UNKNOWN_SOURCE"]).items() if k != "stateValidationSummary"}
    assert not wf.is_v4(v1) and wf.is_v4(_v4([]))
    approval = wf.approve_direction(v1, "d1", APPROVER, strict=False, script_current=True)  # contract off: no check
    assert approval["override"] is None and approval["checkErrorsAtApproval"] == []
    with pytest.raises(wf.ApprovalRefusedError):
        wf.approve_direction(v1, "d1", APPROVER, strict=True, script_current=True)


# --- the storyboard: the consuming stage checks a v4 direction whatever the setting -----------------------------------


@pytest.mark.asyncio
async def test_the_storyboard_refuses_a_v4_direction_approved_with_open_codes(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc(checkErrors=[REVIEW], stateValidationSummary=dict(SUMMARY)))
    service, ref = _service(monkeypatch, runs)
    with pytest.raises(Rc3StoryboardRefused) as refused:
        await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert refused.value.reason == "direction_checks_failed" and ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_the_storyboard_takes_a_v4_direction_approved_as_is_with_a_reason(monkeypatch):
    approval = {"directionDigest": "dd", "approvedBy": "x", "override": {"codes": [REVIEW], "reason": REASON}}
    runs = _FakeRuns(direction=_direction_doc(checkErrors=[REVIEW], stateValidationSummary=dict(SUMMARY),
                                              approval=approval))
    service, _ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(runs.created) == 1


@pytest.mark.asyncio
async def test_the_storyboard_rechecks_a_v1_direction_too(monkeypatch):
    """The workflow contract is always on (intent/1080-rc3-switches-are-too-many-to-set): a v1 approval with open codes and
    no override is refused like a v4 one."""
    runs = _FakeRuns(direction=_direction_doc(checkErrors=[REVIEW]))
    service, _ref = _service(monkeypatch, runs)
    with pytest.raises(Rc3StoryboardRefused) as refused:
        await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert refused.value.reason == "direction_checks_failed" and runs.created == []


# --- the approval route: owner or admin for a v4 direction, whatever the setting --------------------------------------


class _Service:
    def __init__(self, doc):
        self.doc, self.written = doc, []

    def direction_ref(self, *ids):
        return ("direction", ids)

    async def get_run(self, *ids):
        return {"views": {}}

    async def get_direction(self, *ids):
        return self.doc

    async def write_approval(self, ref, decide):
        approval = decide(self.doc)
        self.written.append((ref, approval))
        return approval


def _request(reason=REASON):
    return route.Rc3DirectionApprovalRequest(project_id="p", run_id="r", direction_id="d", direction_digest="d1",
                                             reason=reason)


@pytest.fixture
def route_owner(monkeypatch):

    async def get_project(project_id):
        return {"ownerId": "owner-1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))


@pytest.mark.asyncio
async def test_only_the_owner_or_an_admin_approves_a_v4_direction(monkeypatch, route_owner):
    service = _Service(_v4([REVIEW]))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_direction(_request(), SimpleNamespace(uid="someone-else", role="user"))
    assert refused.value.status_code == 403 and service.written == []
    with pytest.raises(HTTPException) as refused:  # strict: the open code needs a reason
        await route.approve_rc3_direction(_request(reason=None), SimpleNamespace(uid="owner-1", role="user"))
    assert refused.value.status_code == 409 and refused.value.detail["code"] == "override_reason_required"
    out = await route.approve_rc3_direction(_request(), SimpleNamespace(uid="owner-1", role="user"))
    assert out["approval"]["override"] == {"codes": [REVIEW], "reason": REASON}
    await route.approve_rc3_direction(_request(), SimpleNamespace(uid="someone-else", role="admin"))
    assert len(service.written) == 2


@pytest.mark.asyncio
async def test_a_v1_direction_is_approved_by_the_same_rule(monkeypatch, route_owner):
    """The workflow contract is always on: only the owner or an admin decides, and an open code needs a reason."""
    v1 = {k: v for k, v in _v4([REVIEW]).items() if k != "stateValidationSummary"}
    service = _Service(v1)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_direction(_request(reason=None), SimpleNamespace(uid="someone-else", role="user"))
    assert refused.value.status_code == 403 and service.written == []
    out = await route.approve_rc3_direction(_request(), SimpleNamespace(uid="owner-1", role="user"))
    assert out["approval"]["override"] == {"codes": [REVIEW], "reason": REASON} and len(service.written) == 1

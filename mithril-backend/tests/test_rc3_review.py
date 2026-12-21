"""The PD can continue an RC3 document the model marked for review, with a recorded reason.

Test run 2026-11-13: the storyboard came back "review" then "ready" on identical input, and three
video plans came back failed / review / review, with no way forward but a Firestore edit.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.deps import CurrentUser
from app.api.routes import rc3_review as route
from app.core import rc3_review as core
from app.models.job import Rc3ReviewContinueRequest
from app.services.firestore import Rc3ReviewRefused

USER = CurrentUser(uid="u1", email="pd@example.com", name="PD")
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}


# --- rules ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,doc,expected",
    [
        ("storyboard", {"status": "ready", "storyboard": {"frames": []}}, core.NOT_IN_REVIEW),
        ("storyboard", {"status": "review"}, core.NO_RESULT),
        ("storyboard", {"status": "review", "storyboard": {"f": 1}, "checkErrors": ["X"]}, core.HAS_CHECK_ERRORS),
        ("storyboard", {"status": "review", "storyboard": {"f": 1}, "checkErrors": []}, None),
        ("direction", {"status": "review", "direction": {"shots": []}, "checkErrors": ["ACTING_SCOPE"]}, core.HAS_CHECK_ERRORS),
        # 12-17: errors an approval clears with a reason do not stop a direction going on past review.
        ("direction", {"status": "review", "direction": {"shots": []}, "checkErrors": ["SHOT_BUDGET"]}, None),
        ("direction", {"status": "review", "direction": {"shots": []}, "checkErrors": ["SHOT_BUDGET", "STATE_REVIEW:S001:X"]}, None),
        ("direction", {"status": "review", "direction": {"shots": []}, "checkErrors": ["SHOT_BUDGET", "ACTING_SCOPE"]}, core.HAS_CHECK_ERRORS),
        ("direction", {"status": "review", "direction": {"shots": []}, "checkErrors": ["SHOT_BUDGET", "state_unavailable:viewpoints"]}, core.HAS_CHECK_ERRORS),
        ("storyboard", {"status": "review", "storyboard": {"f": 1}, "checkErrors": ["SHOT_BUDGET"]}, core.HAS_CHECK_ERRORS),
        ("direction", {"status": "review", "direction": {"shots": [1]}}, None),
        ("video", {"status": "review", "plan": {"jobs": []}}, core.NO_RESULT),
        ("video", {"status": "review", "plan": {"j": 1}, "generation": {"j": 1}, "planChecks": ["NO_JOBS"]}, core.HAS_CHECK_ERRORS),
        ("video", {"status": "review", "plan": {"j": 1}, "generation": {"j": 1}, "planChecks": []}, None),
        ("video", {"status": "blocked", "plan": {"j": 1}, "generation": {"j": 1}}, core.NOT_IN_REVIEW),
    ],
)
def test_refusal(kind, doc, expected):
    assert core.refusal(kind, doc) == expected


def test_clean_reason():
    assert core.clean_reason("  ok? ") is None
    assert core.clean_reason("Checked: the phone is not in the dream") == "Checked: the phone is not in the dream"
    assert core.clean_reason("x" * (core.MAX_REASON_CHARS + 1)) is None
    assert core.clean_reason(None) is None


def test_override_fields_record_who_why_and_the_issues():
    fields = core.override_fields({"issues": [ISSUE]}, {"id": "u1", "name": "PD"}, "Reason here", "T")
    assert fields == {
        "status": "ready",
        "reviewOverride": {"by": {"id": "u1", "name": "PD"}, "at": "T", "reason": "Reason here", "issues": [ISSUE],
                           "digest": None},
    }


# --- route ---------------------------------------------------------------------------------


class FakeService:
    def __init__(self, doc=None, refuse=None):
        self.doc = doc or {"status": "review", "storyboard": {"frames": [{"shot_id": "SH1"}]}}
        self.refuse = refuse
        self.calls = []

    async def continue_review(self, *args):
        self.calls.append(args)
        if self.refuse:
            raise Rc3ReviewRefused(self.refuse, self.refuse)
        return self.doc


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(service=FakeService(), enabled=True)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: state.service)
    monkeypatch.setattr(
        route, "get_settings", lambda: SimpleNamespace(rc3_review_override_enabled=state.enabled)
    )

    async def get_project(project_id):
        return {"ownerId": USER.uid}  # the decider check is always on (the workflow contract)

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    return state


def _request(**overrides):
    fields = dict(
        kind="storyboard", project_id="p", run_id="r", direction_id="d", storyboard_id="sb",
        reason="Checked the issues; continuing",
    )
    fields.update(overrides)
    return Rc3ReviewContinueRequest(**fields)


async def _refusal(**overrides):
    with pytest.raises(HTTPException) as err:
        await route.continue_rc3_review(_request(**overrides), USER)
    return err.value


@pytest.mark.asyncio
async def test_gate_off_refuses_and_writes_nothing(env):
    env.enabled = False
    error = await _refusal()
    assert error.status_code == 403 and error.detail["code"] == "review_override_disabled"
    assert env.service.calls == []


@pytest.mark.asyncio
async def test_a_short_reason_or_a_missing_id_is_422(env):
    assert (await _refusal(reason="ok")).detail["code"] == "bad_reason"
    assert (await _refusal(kind="video", plan_id=None)).detail["code"] == "missing_id"
    assert (await _refusal(kind="storyboard", storyboard_id=None)).detail["code"] == "missing_id"
    assert env.service.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("reason,code", [("not_found", 404), ("not_in_review", 409), ("has_check_errors", 409)])
async def test_refusals_map_to_status_codes(env, reason, code):
    env.service.refuse = reason
    error = await _refusal()
    assert error.status_code == code and error.detail["code"] == reason


@pytest.mark.asyncio
async def test_a_continued_storyboard_is_ready_and_draws_nothing(env, monkeypatch):
    # 2026-12-17 (owner): this pinned that continuing queues every frame and asks for their balance. Reviewing a
    # storyboard never pays for pictures: a person starts the keyframes on their own (rc3-frame-jobs/start).
    async def never(*_args, **_kwargs):
        raise AssertionError("continuing a storyboard touched the keyframe queue or the balance")

    from app.api import rc3_spend
    from app.services.firestore import JobQueueService

    monkeypatch.setattr(rc3_spend, "enforce_spend", never)
    monkeypatch.setattr(JobQueueService, "create_rc3_frame_job", never)
    assert not {"enforce_spend", "get_job_queue_service"} & set(vars(route))
    response = await route.continue_rc3_review(_request(editor_name="Mizan"), USER)
    assert response.status == "ready" and response.queued_frames == [] and response.failed_frames == []
    kind, project, run, direction, storyboard, plan, editor, reason = env.service.calls[0]
    assert (kind, project, run, direction, storyboard, plan) == ("storyboard", "p", "r", "d", "sb", None)
    assert editor == {"id": "u1", "name": "Mizan"} and reason == "Checked the issues; continuing"


@pytest.mark.asyncio
async def test_a_continued_video_plan_queues_nothing(env):
    env.service.doc = {"status": "review", "plan": {"j": 1}, "generation": {"j": 1}}
    response = await route.continue_rc3_review(_request(kind="video", plan_id="pl"), USER)
    assert response.kind == "video" and response.queued_frames == []
    assert env.service.calls[0][6] == {"id": "u1", "name": "PD"}  # falls back to the token name


def test_the_override_names_the_document_it_continued():
    """Audit P0.3 (UX-07): pinned to the digest of what the PD continued."""
    fields = core.override_fields({"issues": [], "directionDigest": "dd1"}, {"id": "u1", "name": "PD"}, "Reason here", "T")
    assert fields["reviewOverride"]["digest"] == "dd1"


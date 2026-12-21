"""#1017 step 8 - RC3 cut route, request model and service guards."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api import rc3_gate
from app.api.routes import rc3_cut_jobs as route
from app.models.job import JobStatus, JobType, Rc3CutJobSubmitRequest
from app.services import firestore as fs
from app.services.firestore import JobQueueService, Rc3StoryboardRefused

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")


def clip(shot, **extra):
    return {"shot_id": shot, "video_key": f"k/{shot}.mp4", **extra}


def request(clips=None, **extra):
    return Rc3CutJobSubmitRequest(
        project_id="p",
        run_id="r",
        direction_id="d",
        storyboard_id="s",
        plan_id="plan-1",
        clips=clips if clips is not None else [clip("SH1"), clip("SH2")],
        **extra,
    )


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse
        self.cancelled = []
        self.can_cancel = True

    async def create_rc3_cut_job(self, req, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((req, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    async def get_job(self, job_id):
        return self.job

    async def mark_cancellation_requested(self, job_id):
        self.cancelled.append(job_id)
        return self.can_cancel


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(route, "process_rc3_cut_job", t)
    return t


def test_the_router_is_behind_the_rc3_kill_switch():
    assert route.router in rc3_gate.RC3_ROUTERS
    assert route.router.prefix == "/rc3-cut-jobs"


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_cut_job(request(), USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["plan_not_found", "shot_not_found"])
async def test_refusal_is_404_and_queues_nothing(monkeypatch, task, reason):
    monkeypatch.setattr(
        route, "get_job_queue_service", lambda: _RouteQueue(refuse=Rc3StoryboardRefused(reason, "no"))
    )

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_cut_job(request(), USER)

    assert exc.value.status_code == 404 and task.queued == []


@pytest.mark.asyncio
async def test_status_and_cancel_reject_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_CUT, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    for call in (route.get_rc3_cut_job_status, route.cancel_rc3_cut_job):
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_CLIP, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_cut_job_status("j", USER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_cancel_marks_the_job_and_a_finished_job_is_409(monkeypatch):
    job = SimpleNamespace(type=JobType.RC3_CUT, user_id="u1", status=JobStatus.GENERATING)
    queue = _RouteQueue(job)
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)
    assert (await route.cancel_rc3_cut_job("j", USER))["message"] == "Cancellation requested"
    assert queue.cancelled == ["j"]

    queue.can_cancel = False
    with pytest.raises(HTTPException) as exc:
        await route.cancel_rc3_cut_job("j", USER)
    assert exc.value.status_code == 409


# --- request model ------------------------------------------------------------------------


def test_request_needs_a_clip_and_caps_the_count_and_cue_size():
    with pytest.raises(ValidationError):
        request(clips=[])
    with pytest.raises(ValidationError):
        request(clips=[clip(f"SH{i}") for i in range(61)])
    request(clips=[clip(f"SH{i}") for i in range(28)])  # one framing per shot: 28 clips (batch 1)
    cue = {"start_sec": 0, "end_sec": 1, "text": "가"}
    with pytest.raises(ValidationError):
        request(clips=[clip("SH1", caption_cues=[cue] * 51)])
    with pytest.raises(ValidationError):
        request(clips=[clip("SH1", caption_cues=[{**cue, "text": "가" * 501}])])
    request(clips=[clip("SH1", caption_cues=[cue] * 50)])


def test_request_caps_the_total_caption_text():
    cue = {"start_sec": 0, "end_sec": 1, "text": "가" * 500}
    clips = [clip(f"SH{i}", caption_cues=[cue] * 3) for i in range(14)]  # 21000 chars
    with pytest.raises(ValidationError):
        request(clips=clips)


def test_request_takes_ids_and_keys_not_urls_field_names():
    fields = set(Rc3CutJobSubmitRequest.model_fields)
    assert not {"url", "video_url", "urls"} & fields
    assert "video_key" in request().clips[0].model_dump()


# --- service guards -----------------------------------------------------------------------


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


class _CutRuns:
    def __init__(self, plan="ready"):
        self.plan = (
            {"plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2", "SH3")]}}
            if plan == "ready"
            else plan
        )
        self.cuts = []

    async def get_video_plan(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.plan

    async def create_cut(self, project_id, run_id, direction_id, storyboard_id, plan_id, job_id, fields):
        self.cuts.append((plan_id, job_id, fields))


def _service(monkeypatch, runs):
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, ref


@pytest.mark.asyncio
async def test_create_stores_the_clips_and_a_pending_cut_doc(monkeypatch):
    runs = _CutRuns()
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_cut_job(
        request(captions_enabled=False, export_options={"format": "mov"}), "u1"
    )

    assert job.type == JobType.RC3_CUT and job.rc3_plan_id == "plan-1"
    doc = ref.docs[0]
    assert [c["shot_id"] for c in doc["rc3_cut_clips"]] == ["SH1", "SH2"]
    assert doc["rc3_cut_captions_enabled"] is False and doc["rc3_cut_options"] == {"format": "mov"}
    plan_id, job_id, fields = runs.cuts[0]
    assert (plan_id, job_id) == ("plan-1", job.id)
    assert fields == {"status": "pending", "progress": 0.0, "clipCount": 2, "createdBy": "u1"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, clips, reason",
    [
        (_CutRuns(plan=None), None, "plan_not_found"),
        (_CutRuns(plan={"status": "failed"}), None, "plan_not_found"),
        (_CutRuns(), [clip("SH9")], "shot_not_found"),
        # Final-cut timeline fix (2026-12-18): one shot may repeat, but always with one draw.
        (_CutRuns(), [clip("SH1"), clip("SH1", video_key="k/SH1-old.mp4")], "shot_not_found"),
        (_CutRuns(), [clip("SH1"), clip("SH1"), clip("SH9")], "shot_not_found"),
    ],
)
async def test_create_refusals_write_nothing(monkeypatch, runs, clips, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_cut_job(request(clips=clips), "u1")

    assert exc.value.reason == reason and ref.docs == [] and runs.cuts == []


def test_the_request_limit_matches_what_the_builder_can_render():
    from app.core import video_cut
    from app.models.job import RC3_CUT_MAX_CLIPS

    assert RC3_CUT_MAX_CLIPS == video_cut.MAX_CLIPS


# --- one shot more than once (final-cut timeline fix, 2026-12-18) --------------------------


@pytest.mark.asyncio
async def test_create_keeps_split_halves_and_copies_of_one_shot_in_timeline_order(monkeypatch):
    runs = _CutRuns()
    service, ref = _service(monkeypatch, runs)
    clips = [
        clip("SH1", trim_in=0.0, trim_out=2.0),  # split: first half
        clip("SH2"),
        clip("SH1", trim_in=2.0, trim_out=5.0),  # split: second half, after SH2
        clip("SH1", trim_in=0.0, trim_out=5.0),  # a copy
    ]

    await service.create_rc3_cut_job(request(clips=clips), "u1")

    stored = ref.docs[0]["rc3_cut_clips"]
    assert [(c["shot_id"], c["trim_in"], c["trim_out"]) for c in stored] == [
        ("SH1", 0.0, 2.0), ("SH2", None, None), ("SH1", 2.0, 5.0), ("SH1", 0.0, 5.0),
    ]
    assert runs.cuts[0][2]["clipCount"] == 4


def test_the_clip_refusal_takes_repeats_of_one_draw_and_names_what_is_wrong():
    shots = {"SH1", "SH2"}
    entry = lambda shot, key=None: SimpleNamespace(shot_id=shot, video_key=key or f"k/{shot}.mp4")  # noqa: E731

    assert fs.rc3_cut_clips_refusal(shots, [entry("SH1"), entry("SH1"), entry("SH2"), entry("SH1")]) is None
    assert fs.rc3_cut_clips_refusal(shots, [entry("SH3")]) == "Shot SH3 is not in this plan"
    assert fs.rc3_cut_clips_refusal(shots, [entry("SH1"), entry("SH1", "k/other.mp4")]) == (
        "Shot SH1 is listed with two different draws"
    )


def test_the_request_still_caps_the_entries_at_60_counting_repeats():
    request(clips=[clip("SH1")] * 60)
    with pytest.raises(ValidationError):
        request(clips=[clip("SH1")] * 61)

"""Handoff P1 (persistence): the Step 7 timeline is saved by the backend; the Firestore rules refuse a page write."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import rc3_cut_jobs
from app.models.job import Rc3TimelineSaveRequest

EDIT = {
    "version": 1,
    "entries": [{"id": "S1#a", "shotId": "S1", "videoKey": "v/S1.mp4", "trimIn": 0, "trimOut": 2.5, "volume": 0.8}],
    "shots": [{"shotId": "S1", "videoKey": "v/S1.mp4"}],
}


def body(**extra):
    return {"project_id": "p", "run_id": "r", "direction_id": "d", "storyboard_id": "s", "plan_id": "plan", **extra}


class Runs:
    def __init__(self, plan):
        self.plan, self.writes = plan, []

    async def get_video_plan(self, *ids):
        return self.plan

    async def update_video_plan(self, *args):
        self.writes.append(args)


@pytest.fixture
def allowed(monkeypatch):
    async def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(rc3_cut_jobs, "require_project_access", ok)
    monkeypatch.setattr(rc3_cut_jobs, "require_series_of_project_access", ok)


@pytest.mark.asyncio
async def test_the_timeline_is_written_alone_on_its_plan(monkeypatch, allowed):
    runs = Runs({"status": "ready"})
    monkeypatch.setattr(rc3_cut_jobs, "get_rc3_run_service", lambda: runs)
    answer = await rc3_cut_jobs.save_rc3_timeline(Rc3TimelineSaveRequest(**body(timeline_edit=EDIT)), SimpleNamespace(uid="u"))
    assert answer == {"saved": True}
    assert runs.writes == [("p", "r", "d", "s", "plan", {"timelineEdit": EDIT})]


@pytest.mark.asyncio
async def test_a_plan_that_is_gone_is_404_and_nothing_is_written(monkeypatch, allowed):
    runs = Runs(None)
    monkeypatch.setattr(rc3_cut_jobs, "get_rc3_run_service", lambda: runs)
    with pytest.raises(HTTPException) as caught:
        await rc3_cut_jobs.save_rc3_timeline(Rc3TimelineSaveRequest(**body(timeline_edit=EDIT)), SimpleNamespace(uid="u"))
    assert caught.value.status_code == 404
    assert runs.writes == []


@pytest.mark.parametrize(
    "bad",
    [
        {**EDIT, "version": 2},
        {**EDIT, "extra": True},
        {**EDIT, "entries": [{**EDIT["entries"][0], "trimIn": 3, "trimOut": 1}]},
        {**EDIT, "entries": [{**EDIT["entries"][0], "approval": "x"}]},
        {**EDIT, "entries": [EDIT["entries"][0]] * 241},
    ],
)
def test_only_a_timeline_of_the_right_shape_is_accepted(bad):
    with pytest.raises(ValidationError):
        Rc3TimelineSaveRequest(**body(timeline_edit=bad))


# --- the caption choice (handoff open item) --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_caption_choice_is_written_alone_or_with_the_timeline(monkeypatch, allowed):
    runs = Runs({"status": "ready"})
    monkeypatch.setattr(rc3_cut_jobs, "get_rc3_run_service", lambda: runs)
    user = SimpleNamespace(uid="u")
    await rc3_cut_jobs.save_rc3_timeline(Rc3TimelineSaveRequest(**body(captions_enabled=False)), user)
    await rc3_cut_jobs.save_rc3_timeline(Rc3TimelineSaveRequest(**body(timeline_edit=EDIT, captions_enabled=True)), user)
    assert runs.writes == [
        ("p", "r", "d", "s", "plan", {"captionsEnabled": False}),
        ("p", "r", "d", "s", "plan", {"timelineEdit": EDIT, "captionsEnabled": True}),
    ]


def test_a_save_with_nothing_to_save_is_refused():
    with pytest.raises(ValidationError):
        Rc3TimelineSaveRequest(**body())
    with pytest.raises(ValidationError):
        Rc3TimelineSaveRequest(**body(captions_enabled="maybe"))

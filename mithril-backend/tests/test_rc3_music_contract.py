"""#1044 step 3 - the music contract: models, settings, job fields and track docs."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models.job import (
    RC3_CUT_MAX_CLIPS,
    JobType,
    Rc3CutJobSubmitRequest,
    Rc3CutMusic,
    Rc3MusicJobSubmitRequest,
)
from app.services import firestore as fs
from app.services.firestore import JobQueueService, Rc3RunService, Rc3StoryboardRefused


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


class _Runs:
    def __init__(self, plan="ready"):
        self.plan = (
            {"plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2")]}}
            if plan == "ready"
            else plan
        )
        self.cuts = []
        self.tracks = []

    async def get_video_plan(self, *args):
        return self.plan

    async def create_cut(self, *args):
        self.cuts.append(args)

    async def create_music_track(self, project_id, run_id, direction_id, storyboard_id, plan_id, track_id, fields):
        self.tracks.append((plan_id, track_id, fields))


def _service(monkeypatch, runs):
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, ref


def cut_request(**extra):
    return Rc3CutJobSubmitRequest(
        project_id="p",
        run_id="r",
        direction_id="d",
        storyboard_id="s",
        plan_id="plan-1",
        clips=[{"shot_id": "SH1", "video_key": "k/SH1.mp4"}],
        **extra,
    )


def music_request(**extra):
    base = dict(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", plan_id="plan-1", length_sec=33.5
    )
    base.update(extra)
    return Rc3MusicJobSubmitRequest(**base)


def test_music_has_no_switch_and_the_api_price():
    s = Settings(_env_file=None)
    assert "rc3_music_enabled" not in Settings.model_fields
    assert s.elevenlabs_music_cost_per_min == 0.15


def test_job_type_value():
    assert JobType.RC3_MUSIC.value == "rc3_music"


@pytest.mark.parametrize("length", [0, -1, 180.5])
def test_music_request_refuses_a_length_outside_the_cut_limit(length):
    with pytest.raises(ValidationError):
        music_request(length_sec=length)


def test_music_request_accepts_the_cut_limit():
    assert music_request(length_sec=180).length_sec == 180


def test_cut_request_music_is_optional_and_capped():
    assert cut_request().music is None
    assert cut_request(music={"track_id": "t1"}).music == Rc3CutMusic(track_id="t1", muted_shot_ids=[])
    with pytest.raises(ValidationError):
        # Merge (#1057): the cap is the cut's clip cap, 60 in rc4 (was 20 on sandbox).
        cut_request(music={"track_id": "t1", "muted_shot_ids": [f"SH{i}" for i in range(RC3_CUT_MAX_CLIPS + 1)]})


@pytest.mark.asyncio
async def test_cut_job_without_music_stores_none(monkeypatch):
    service, ref = _service(monkeypatch, _Runs())
    await service.create_rc3_cut_job(cut_request(), "u1")
    assert ref.docs[0]["rc3_cut_music"] is None


@pytest.mark.asyncio
async def test_cut_job_stores_the_picked_track_and_mutes(monkeypatch):
    service, ref = _service(monkeypatch, _Runs())
    await service.create_rc3_cut_job(
        cut_request(music={"track_id": "t1", "muted_shot_ids": ["SH1"]}), "u1"
    )
    assert ref.docs[0]["rc3_cut_music"] == {"track_id": "t1", "muted_shot_ids": ["SH1"]}


@pytest.mark.asyncio
async def test_music_job_stores_the_length_and_a_pending_track_doc(monkeypatch):
    runs = _Runs()
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_music_job(music_request(), "u1")

    assert job.type == JobType.RC3_MUSIC and job.rc3_plan_id == "plan-1"
    assert ref.docs[0]["rc3_music_length_sec"] == 33.5
    plan_id, track_id, fields = runs.tracks[0]
    assert (plan_id, track_id) == ("plan-1", job.id)
    assert fields["status"] == "pending" and fields["jobId"] == job.id
    assert fields["requestedSec"] == 33.5 and fields["createdBy"] == "u1"


@pytest.mark.asyncio
@pytest.mark.parametrize("plan", [None, {"status": "failed"}])
async def test_music_job_refuses_a_missing_plan_and_writes_nothing(monkeypatch, plan):
    runs = _Runs(plan=plan)
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_music_job(music_request(), "u1")

    assert exc.value.reason == "plan_not_found" and ref.docs == [] and runs.tracks == []


# --- Rc3RunService track docs ----------------------------------------------------------


class _Snap:
    def __init__(self, id, data):
        self.id, self._data, self.exists = id, data, data is not None

    def to_dict(self):
        return self._data


class _Ref:
    def __init__(self, store, path):
        self.store, self.path = store, path

    def collection(self, name):
        return _Ref(self.store, self.path + [name])

    def document(self, doc_id):
        return _Ref(self.store, self.path + [doc_id])

    async def set(self, data, merge=False):
        key = tuple(self.path)
        self.store[key] = {**self.store.get(key, {}), **data} if merge else dict(data)

    async def get(self):
        return _Snap(self.path[-1], self.store.get(tuple(self.path)))

    async def stream(self):
        for key, data in list(self.store.items()):
            if list(key[:-1]) == self.path:
                yield _Snap(key[-1], data)


def _run_service(store):
    service = Rc3RunService.__new__(Rc3RunService)
    service._video_plan_ref = lambda *a: _Ref(store, ["plans", a[-1]])
    return service


@pytest.mark.asyncio
async def test_track_docs_round_trip_and_stay_listed():
    store = {}
    runs = _run_service(store)
    args = ("p", "r", "d", "s", "plan-1")

    await runs.create_music_track(*args, "t1", {"status": "pending"})
    await runs.update_music_track(*args, "t1", {"status": "completed", "lengthSec": 34.0})
    await runs.create_music_track(*args, "t2", {"status": "failed"})

    got = await runs.get_music_track(*args, "t1")
    assert got["status"] == "completed" and got["lengthSec"] == 34.0 and "createdAt" in got
    assert await runs.get_music_track(*args, "nope") is None
    listed = await runs.list_music_tracks(*args)
    assert sorted(t["trackId"] for t in listed) == ["t1", "t2"]

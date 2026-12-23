"""#1186: cut rules, setting, job, storage, worker and routes for a storyboard made from a finished video."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals
from app.api.routes import rc3_finished_video_jobs as routes
from app.config import Settings
from app.core.finished_video import check_cuts, pick_cuts
from app.models.job import (
    JobStatus,
    JobType,
    Rc3FinishedVideoCutsRequest,
    Rc3FinishedVideoJobSubmitRequest,
)
from app.services.firestore import JobQueueService, Rc3RunService
from app.services.rc3_running_guard import running_match
from app.workers.handlers import rc3_finished_video as worker


def test_too_many_keeps_the_strongest_in_time_order():
    assert pick_cuts([(2.0, 30), (4.0, 90), (6.0, 10), (8.0, 50)], 3, 10.0) == ([4.0, 8.0], [])


def test_exact_count():
    assert pick_cuts([(3.0, 40), (7.0, 60)], 3, 10.0) == ([3.0, 7.0], [])


def test_too_few_halves_the_longest_piece_and_marks_it():
    assert pick_cuts([(2.0, 40)], 3, 10.0) == ([2.0, 6.0], [6.0])


def test_none_detected():
    assert pick_cuts([], 4, 8.0) == ([2.0, 4.0, 6.0], [2.0, 4.0, 6.0])


def test_one_shot_has_no_cuts():
    assert pick_cuts([(2.0, 40)], 1, 10.0) == ([], [])


def test_skips_cuts_close_to_a_stronger_one_or_an_end():
    scored = [(0.2, 99), (9.8, 98), (5.0, 80), (5.3, 70), (7.0, 20)]
    assert pick_cuts(scored, 3, 10.0) == ([5.0, 7.0], [])


@pytest.mark.parametrize("shots", [3, 7])
def test_exactly_minimum_length_spaces_evenly(shots):
    cuts, guessed = pick_cuts([], shots, shots * 0.5)
    assert cuts == guessed == [i * 0.5 for i in range(1, shots)]
    check_cuts(cuts, shots, shots * 0.5)


def test_unhalvable_replaces_the_detected_cuts_too():
    cuts, guessed = pick_cuts([(0.9, 50)], 3, 1.8)
    assert cuts == guessed == pytest.approx([0.6, 1.2])


def test_skips_cuts_outside_the_video():
    assert pick_cuts([(11.0, 99), (-0.6, 98), (4.0, 10)], 2, 10.0) == ([4.0], [])


@pytest.mark.parametrize("shots", [0, -1])
def test_no_shots_fails(shots):
    with pytest.raises(ValueError, match="at least one shot"):
        pick_cuts([(2.0, 40)], shots, 10.0)


def test_too_short_fails():
    with pytest.raises(ValueError, match="too short"):
        pick_cuts([], 4, 1.9)


@pytest.mark.parametrize(
    "cuts",
    [
        [3.0],  # too few
        [3.0, 5.0, 7.0],  # too many
        [7.0, 3.0],  # out of order
        [3.0, 3.4],  # piece under 0.5 s
        [0.4, 5.0],
        [5.0, 9.6],
        [5.0, 12.0],  # past the end
        [5.0, float("nan")],
    ],
)
def test_check_cuts_refuses(cuts):
    with pytest.raises(ValueError):
        check_cuts(cuts, 3, 10.0)


def test_check_cuts_accepts():
    check_cuts([0.5, 9.5], 3, 10.0)
    check_cuts([], 1, 0.5)


def test_the_page_is_told_only_while_the_service_switch_is_on(monkeypatch):
    assert Settings.model_fields["rc3_video_storyboard_enabled"].default is False
    for on in (False, True):
        settings = Settings(rc3_video_storyboard_enabled=on)
        monkeypatch.setattr(rc3_approvals, "get_settings", lambda settings=settings: settings)
        assert asyncio.run(rc3_approvals.rc3_config(USER)).get("videoStoryboard") is (True if on else None)


def test_the_job_names_its_direction_and_the_guard_targets_it():
    service = JobQueueService.__new__(JobQueueService)
    ref = SimpleNamespace(set=AsyncMock())
    service._job_ref = lambda job_id: ref
    request = Rc3FinishedVideoJobSubmitRequest(project_id="p", run_id="r", direction_id="d", s3_video_url="u")

    job = asyncio.run(service.create_rc3_finished_video_job(request, "user"))

    assert (job.type, job.rc3_run_id, job.rc3_direction_id) == (JobType.RC3_FINISHED_VIDEO, "r", "d")
    stored = ref.set.await_args.args[0]
    assert running_match([stored], job.type.value, {"rc3_direction_id": "d"})
    assert not running_match([stored], job.type.value, {"rc3_direction_id": "other"})


def test_saving_finished_video_writes_that_field_only():
    service = Rc3RunService.__new__(Rc3RunService)
    ref = SimpleNamespace(update=AsyncMock())
    service._direction_ref = lambda *ids: ref

    asyncio.run(service.update_direction("p", "r", "d", {"finishedVideo": {"cuts": []}}))

    ref.update.assert_awaited_once_with({"finishedVideo": {"cuts": []}})


URL = "https://cdn.test/projects/p/source_clips/v.mp4"


def _run_worker(monkeypatch, *, duration=10.0, download=None, probe=None, refused=False, status=JobStatus.PENDING):
    job = SimpleNamespace(id="j", project_id="p", rc3_run_id="r", rc3_direction_id="d", user_id="u", status=status,
                          type=JobType.RC3_FINISHED_VIDEO)
    queue = SimpleNamespace(get_job=AsyncMock(return_value=job), update_job_status=AsyncMock(), fail_job=AsyncMock())
    direction = {"direction": {"shots": [{}, {}, {}]}, "directionDigest": "g"}
    runs = SimpleNamespace(get_direction=AsyncMock(return_value=direction), update_direction=AsyncMock())

    async def check_source(user, project_id, url):
        if refused:
            raise worker.VideoJobRefused()
        return url

    async def fake_download(url, path):
        Path(path).write_bytes(b"x")

    monkeypatch.setattr(worker, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(worker, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(worker, "bind_job_context", lambda job: None)
    monkeypatch.setattr(worker, "check_source", check_source)
    monkeypatch.setattr(worker, "_download", download or fake_download)
    monkeypatch.setattr(worker, "_probe", probe or (lambda path: duration))
    monkeypatch.setattr(worker, "_detect", lambda path: [(4.0, 90.0)])
    asyncio.run(worker.process_rc3_finished_video("j", URL))
    return queue, runs


def test_a_success_writes_finished_video_once(monkeypatch):
    queue, runs = _run_worker(monkeypatch)

    runs.update_direction.assert_awaited_once()
    saved = runs.update_direction.await_args.args[3]["finishedVideo"]
    assert (saved["cuts"], saved["guessedCuts"], saved["detectedCount"]) == ([4.0, 7.0], [7.0], 1)
    assert (saved["videoUrl"], saved["durationSec"], saved["directionDigest"], saved["jobId"]) == (URL, 10.0, "g", "j")
    assert queue.update_job_status.await_args.args[1] == JobStatus.COMPLETED


def _raises(error):
    def fail(path):
        raise error

    return fail


@pytest.mark.parametrize(
    "setup, message",
    [
        ({"probe": _raises(worker.FinishedVideoError(worker._UNREADABLE))}, "not a readable video"),
        ({"download": AsyncMock(side_effect=worker.FinishedVideoError(worker._TOO_LARGE))}, "larger than 512 MB"),
        ({"download": AsyncMock(side_effect=OSError("boom"))}, "could not be processed"),
        ({"duration": 1.0}, "too short"),
        ({"refused": True}, str(worker.VideoJobRefused())),
    ],
)
def test_a_failure_leaves_the_direction_alone(monkeypatch, setup, message):
    queue, runs = _run_worker(monkeypatch, **setup)

    runs.update_direction.assert_not_awaited()
    assert message in queue.fail_job.await_args.args[2]


def test_a_second_delivery_does_nothing(monkeypatch):
    queue, runs = _run_worker(monkeypatch, status=JobStatus.COMPLETED)

    runs.update_direction.assert_not_awaited()
    queue.update_job_status.assert_not_awaited()
    queue.fail_job.assert_not_awaited()


@pytest.mark.parametrize("headers", [{"content-length": "11"}, {}])
def test_download_refuses_a_large_file(monkeypatch, tmp_path, headers):
    async def body():
        yield b"x" * 11

    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=headers, content=body()))
    client = httpx.AsyncClient
    monkeypatch.setattr(worker.httpx, "AsyncClient", lambda **kwargs: client(transport=transport, **kwargs))
    monkeypatch.setattr(worker, "MAX_BYTES", 10)

    with pytest.raises(worker.FinishedVideoError, match="larger than"):
        asyncio.run(worker._download(URL, str(tmp_path / "v.mp4")))


@pytest.mark.parametrize(
    "data",
    [{}, {"format": {"duration": "3"}, "streams": [{"codec_type": "audio"}]}],
)
def test_probe_refuses_what_is_not_a_video(monkeypatch, data):
    monkeypatch.setattr(worker, "_run_ffprobe", lambda path: data)

    with pytest.raises(worker.FinishedVideoError, match="not a readable video"):
        worker._probe("v.mp4")


def test_detect_scores_each_cut(tmp_path):
    """The real detector on a made video: black, then white at 1 s, then black at 2 s."""
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    pytest.importorskip("scenedetect")
    path = str(tmp_path / "v.mp4")
    video = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 30, (64, 64))
    for level in (0, 255, 0):
        for _ in range(30):
            video.write(np.full((64, 64, 3), level, np.uint8))
    video.release()

    cuts = worker._detect(path)

    assert [time for time, _ in cuts] == pytest.approx([1.0, 2.0], abs=0.05)
    assert all(score > 27 for _, score in cuts)


def test_detect_reads_the_score_of_the_cut_itself_at_a_variable_frame_rate(monkeypatch):
    """Two frames that round to one frame number: the cut is the second, so its score is the second's."""
    scenedetect = pytest.importorskip("scenedetect")
    from fractions import Fraction

    from scenedetect.common import FrameTimecode, Timecode

    first, cut = (FrameTimecode(Timecode(pts=pts, time_base=Fraction(1, 1000)), fps=Fraction(24)) for pts in (150, 155))
    assert first.frame_num == cut.frame_num

    class Manager:
        def __init__(self, stats):
            stats.set_metrics(first, {"content_val": 1.0})
            stats.set_metrics(cut, {"content_val": 90.0})

        def add_detector(self, detector):
            pass

        def detect_scenes(self, video):
            pass

        def get_scene_list(self):
            return [(first, cut), (cut, cut)]

    monkeypatch.setattr(scenedetect, "SceneManager", Manager)
    monkeypatch.setattr(scenedetect, "open_video", lambda path: None)

    assert [score for _, score in worker._detect("v.mp4")] == [90.0]


def test_detect_refuses_a_file_opencv_cannot_open(tmp_path):
    pytest.importorskip("scenedetect")
    path = tmp_path / "v.mp4"
    path.write_bytes(b"not a video" * 100)

    with pytest.raises(worker.FinishedVideoError, match="not a readable video"):
        worker._detect(str(path))


USER = SimpleNamespace(uid="u", role=None)
IDS = {"project_id": "p", "run_id": "r", "direction_id": "d"}


@pytest.fixture
def api(monkeypatch):
    """The routes with everything outside them faked; ``state.direction`` is the stored direction."""
    video = {"jobId": "j", "durationSec": 10.0, "cuts": [4.0, 7.0], "guessedCuts": [7.0], "picks": {"a": 0.1}}
    state = SimpleNamespace(
        direction={
            "direction": {"shots": [{"shot_id": "a"}, {"shot_id": "b"}, {"shot_id": "c"}]},
            "directionDigest": "g", "approval": {"directionDigest": "g"}, "finishedVideo": video,
        },
        created=[], queued=[], written=[], source_refused=False, running=False,
        enabled=True, project={"videoStoryboard": True},
    )

    async def allowed(*args):
        return None

    async def accessible_project(project_id, user):
        return state.project

    async def check_source(user, project_id, url):
        if state.source_refused:
            raise routes.VideoJobRefused()
        return url

    async def refuse_if_running(*args):
        if state.running:
            raise HTTPException(status_code=409, detail={"code": "already_running"})

    async def create_once(project_id, job_type, target, create):
        return await create()

    async def create_job(request, user_id):
        state.created.append(request)
        return SimpleNamespace(id="j2", status=JobStatus.PENDING, created_at="2026-12-23T00:00:00Z")

    async def get_direction(*ids):
        return state.direction

    async def transact_direction(project_id, run_id, direction_id, decide):
        fields = decide(state.direction)
        state.written.append(fields)
        return fields

    async def kiq(*args):
        state.queued.append(args)

    monkeypatch.setattr(routes, "get_settings", lambda: Settings(rc3_video_storyboard_enabled=state.enabled))
    monkeypatch.setattr(routes, "accessible_project", accessible_project)
    monkeypatch.setattr(routes, "require_series_of_project_access", allowed)
    monkeypatch.setattr(routes, "check_source", check_source)
    monkeypatch.setattr(routes, "refuse_if_running", refuse_if_running)
    monkeypatch.setattr(routes, "create_once", create_once)
    monkeypatch.setattr(routes, "get_job_queue_service", lambda: SimpleNamespace(create_rc3_finished_video_job=create_job))
    monkeypatch.setattr(routes, "get_rc3_run_service", lambda: SimpleNamespace(
        get_direction=get_direction, transact_direction=transact_direction))
    monkeypatch.setattr(routes, "process_rc3_finished_video_job", SimpleNamespace(kiq=kiq))
    return state


def _submit(**fields):
    request = Rc3FinishedVideoJobSubmitRequest(**{**IDS, "s3_video_url": URL, **fields})
    return asyncio.run(routes.submit_rc3_finished_video_job(request, USER))


def _save(**fields):
    request = Rc3FinishedVideoCutsRequest(**{**IDS, "job_id": "j", "cuts": [3.0, 6.0], **fields})
    return asyncio.run(routes.save_rc3_finished_video_cuts(request, USER))


def test_submit_queues_the_job_with_the_video(api):
    assert _submit().job_id == "j2"
    assert api.queued == [("j2", URL)]


@pytest.mark.parametrize(
    "setup, status",
    [
        (lambda api: setattr(api, "source_refused", True), 403),
        (lambda api: api.direction.pop("approval"), 409),
        (lambda api: api.direction.update(approval={"directionDigest": "old"}), 409),
        (lambda api: setattr(api, "running", True), 409),
    ],
)
def test_submit_refusals_create_no_job(api, setup, status):
    setup(api)

    with pytest.raises(HTTPException) as caught:
        _submit()

    assert caught.value.status_code == status
    assert api.created == [] and api.queued == []


@pytest.mark.parametrize("call", [_submit, _save])
@pytest.mark.parametrize(
    "off", [{"enabled": False}, {"project": {}}, {"project": {"videoStoryboard": False}}],
    ids=["service-off", "never-turned-on", "turned-off"],
)
def test_switched_off_gets_404(api, call, off):
    vars(api).update(off)

    with pytest.raises(HTTPException) as caught:
        call()

    assert caught.value.status_code == 404
    assert api.created == [] and api.written == []


def test_save_writes_the_cuts_and_keeps_the_rest(api):
    saved = _save(guessed_cuts=[6.0])["finishedVideo"]

    assert (saved["cuts"], saved["guessedCuts"], saved["picks"]) == ([3.0, 6.0], [6.0], {"a": 0.1})
    assert saved["jobId"] == "j" and saved["editedAt"]
    assert _save(picks={"b": 0.9})["finishedVideo"]["picks"] == {"b": 0.9}


@pytest.mark.parametrize(
    "fields, status",
    [
        ({"job_id": "older"}, 409),
        ({"cuts": [3.0]}, 400),
        ({"cuts": [3.0, 3.2]}, 400),
        ({"guessed_cuts": [5.0]}, 400),
        ({"picks": {"zz": 0.5}}, 400),
    ],
)
def test_save_refusals_write_nothing(api, fields, status):
    with pytest.raises(HTTPException) as caught:
        _save(**fields)

    assert caught.value.status_code == status
    assert api.written == []

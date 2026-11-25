"""#1017 step 8 - RC3 cut handler: key checks (D14), left-out shots, cut doc, finalVideoUrl."""

import os
from types import SimpleNamespace

import pytest

from app.core import video_cut
from app.models.job import JobStatus, JobType
from app.workers.handlers import rc3_cut_generation as handler

SHOTS = ["SH1", "SH2", "SH3"]
PLAN = {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s], "request_duration_sec": 5} for s in SHOTS]}


def clip_doc(shot, key=None, history=()):
    return {
        "shotId": shot,
        "status": "done",
        "videoKey": key or f"k/{shot}-new.mp4",
        "history": [{"videoKey": h} for h in history],
    }


def make_job(clips, captions=True, options=None):
    return SimpleNamespace(
        id="cut-1234567890",
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        rc3_storyboard_id="sb-1",
        rc3_plan_id="plan-1",
        rc3_cut_clips=clips,
        rc3_cut_captions_enabled=captions,
        rc3_cut_options=options,
        user_id="u1",
        type=JobType.RC3_CUT,
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )


def item(shot, key=None, **extra):
    return {"shot_id": shot, "video_key": key or f"k/{shot}-new.mp4", **extra}


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []
        self.updates = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def update_job(self, job_id, **fields):
        self.updates.append(fields)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeRuns:
    def __init__(self, clips):
        self.plan = {"status": "ready", "plan": PLAN}
        self.clips = clips
        self.cut_writes = []
        self.final = []
        self.tracks = {}

    async def get_video_plan(self, *args):
        return self.plan

    async def list_clips(self, *args):
        return self.clips

    async def update_cut(self, project_id, run_id, direction_id, storyboard_id, plan_id, job_id, fields):
        self.cut_writes.append(fields)

    async def get_music_track(self, *args):
        return self.tracks.get(args[-1])

    async def set_project_final_video(self, project_id, url):
        self.final.append((project_id, url))

    def cut(self):
        merged = {}
        for fields in self.cut_writes:
            merged.update(fields)
        return merged


class Env:
    pass


@pytest.fixture
def env(monkeypatch):
    e = Env()
    e.downloads = []
    e.uploads = []
    e.ffmpeg_args = []
    e.ffmpeg_runs = []
    e.text_files = {}
    e.ffmpeg_error = None
    e.ffmpeg_runs = []
    e.measure_runs = []
    e.probe = (5.0, True)

    e.runs = FakeRuns([clip_doc(s, history=[f"k/{s}-old.mp4"]) for s in SHOTS])

    async def download(key, **kwargs):
        e.downloads.append(key)
        return b"video"

    async def upload(key, data, *, content_type="application/octet-stream", bucket=None):
        e.uploads.append((key, data, content_type))
        return f"https://cdn/{key}"

    async def probe(path):
        return e.probe

    async def run_ffmpeg(args, total_sec, on_progress):
        if e.ffmpeg_error:
            raise e.ffmpeg_error
        e.ffmpeg_args = args
        e.ffmpeg_runs.append((list(args), total_sec))
        with open(args[-1], "wb") as f:
            f.write(b"cut-bytes")
        await on_progress(0.5)

    monkeypatch.setattr(handler.s3, "download_binary_object", download)
    monkeypatch.setattr(handler.s3, "upload_binary_object", upload)
    async def measure(args):
        e.measure_runs.append(args)
        return video_cut.LoudnormMeasure(-20.0, -3.0, 5.0, -30.0, 0.5)

    monkeypatch.setattr(handler, "_measure_loudnorm", measure)
    monkeypatch.setattr(handler, "_probe", probe)
    monkeypatch.setattr(handler, "_run_ffmpeg", run_ffmpeg)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: e.runs)

    def install(job):
        e.job = job
        e.queue = FakeQueue(job)
        monkeypatch.setattr(handler, "get_job_queue_service", lambda: e.queue)

    e.install = install
    return e


@pytest.mark.asyncio
async def test_cuts_in_request_order_uploads_and_writes_the_cut_doc_and_final_url(env):
    env.install(make_job([item("SH2"), item("SH1")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    assert env.downloads == ["k/SH2-new.mp4", "k/SH1-new.mp4"]
    key = "projects/proj-1/rc3/run-1/cuts/cut-1234567890.mp4"
    assert env.uploads == [(key, b"cut-bytes", "video/mp4")]
    cut = env.runs.cut()
    assert cut["status"] == "completed" and cut["videoKey"] == key
    assert cut["videoUrl"] == "https://cdn/" + key
    assert cut["downloadFileName"] == "rc3-cut-cut-1234.mp4"
    assert cut["durationSec"] == 10.0
    assert cut["leftOut"] == ["SH3"]
    assert cut["latencyMs"] >= 0 and "renderSec" in cut
    assert env.runs.final == [("proj-1", "https://cdn/" + key)]
    assert env.queue.statuses == [
        JobStatus.PREPARING, JobStatus.GENERATING, JobStatus.UPLOADING, JobStatus.COMPLETED,
    ]


@pytest.mark.asyncio
async def test_an_older_draw_from_history_is_accepted(env):
    env.install(make_job([item("SH1", "k/SH1-old.mp4")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed" and env.downloads == ["k/SH1-old.mp4"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key",
    ["k/SH2-new.mp4", "k/SH2-old.mp4", "https://evil.example/x.mp4", "../other/project.mp4"],
)
async def test_a_key_that_is_not_that_clips_draw_fails_and_uploads_nothing(env, key):
    # SH1 asked with a key that belongs to another clip, or to no clip at all.
    env.install(make_job([item("SH1", key)]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "failed"
    assert env.queue.failures[0][0] == "invalid_request"
    assert "SH1" in env.queue.failures[0][1]
    assert env.downloads == [] and env.uploads == [] and env.runs.final == []
    cut = env.runs.cut()
    assert cut["status"] == "failed" and cut["error"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_a_shot_without_a_clip_doc_fails_invalid_request(env):
    env.runs.clips = [clip_doc("SH2")]
    env.install(make_job([item("SH1")]))

    await handler.process_rc3_cut("cut-1234567890")

    assert env.queue.failures[0][0] == "invalid_request" and env.uploads == []


@pytest.mark.asyncio
async def test_a_clip_with_no_length_fails_invalid_request(env):
    env.probe = (0.0, True)
    env.install(make_job([item("SH1")]))

    await handler.process_rc3_cut("cut-1234567890")

    assert env.queue.failures[0][0] == "invalid_request" and env.uploads == []


@pytest.mark.asyncio
async def test_a_cut_over_the_limit_fails_invalid_request_without_rendering(env):
    env.probe = (301.0, True)  # 602 s > MAX_TOTAL_SEC
    env.install(make_job([item("SH1"), item("SH2")]))

    await handler.process_rc3_cut("cut-1234567890")

    assert env.queue.failures[0][0] == "invalid_request"
    assert env.ffmpeg_args == [] and env.uploads == []


@pytest.mark.asyncio
async def test_a_cut_over_one_graph_renders_segments_then_joins_and_uploads_the_join(env):
    shots = [f"SH{i}" for i in range(1, 26)]
    env.runs = FakeRuns([clip_doc(s) for s in shots])
    env.runs.plan = {
        "status": "ready",
        "plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in shots]},
    }
    env.install(make_job([item(s) for s in shots], options={"format": "mov"}))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    outputs = [args[-1] for args, _ in env.ffmpeg_runs]
    assert [os.path.basename(o) for o in outputs] == ["segment_0.mp4", "segment_1.mp4", "cut.mov"]
    assert [total for _, total in env.ffmpeg_runs] == [100.0, 25.0, 125.0]
    join = env.ffmpeg_runs[-1][0]
    assert join[join.index("-f") + 1] == "concat" and "-filter_complex" not in join
    assert env.uploads[0][0].endswith(".mov") and env.uploads[0][1] == b"cut-bytes"
    assert env.runs.cut()["durationSec"] == 125.0 and env.runs.cut()["leftOut"] == []


@pytest.mark.asyncio
async def test_a_render_failure_is_recorded_and_uploads_nothing(env):
    env.ffmpeg_error = handler.CutFailedError("internal_error", "ffmpeg failed: boom")
    env.install(make_job([item("SH1")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "failed" and env.uploads == [] and env.runs.final == []
    assert env.runs.cut()["error"] == {"code": "internal_error", "message": "ffmpeg failed: boom"}
    assert env.queue.failures == [("internal_error", "ffmpeg failed: boom")]


@pytest.mark.asyncio
async def test_unexpected_errors_still_reach_the_cut_doc(env, monkeypatch):
    async def boom(key, **kwargs):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(handler.s3, "download_binary_object", boom)
    env.install(make_job([item("SH1")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "failed"
    assert env.runs.cut()["status"] == "failed" and "s3 down" in env.runs.cut()["error"]["message"]


@pytest.mark.asyncio
async def test_a_cancelled_job_stops_before_rendering(env):
    env.install(make_job([item("SH1")]))
    env.job.cancellation_requested = True

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "cancelled"
    assert env.queue.statuses[-1] == JobStatus.CANCELLED
    assert env.ffmpeg_args == [] and env.uploads == []
    assert env.runs.cut()["status"] == "cancelled"


@pytest.mark.asyncio
async def test_options_and_captions_reach_the_builder(env):
    env.install(
        make_job(
            [
                item(
                    "SH1",
                    caption_cues=[{"start_sec": 0.0, "end_sec": 1.0, "text": "안녕"}],
                    trim_in=1,
                    trim_out=4,
                )
            ],
            options={"format": "mov", "aspect": "9:16", "resolution": 1080},
        )
    )

    await handler.process_rc3_cut("cut-1234567890")

    graph = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    assert "scale=1080:1920" in graph
    assert env.ffmpeg_args[-3:-1] == ["-f", "mov"]
    # The cue ends before the trim starts (source 0-1 s, trim from 1 s): no caption is drawn.
    assert "drawtext" not in graph
    assert env.uploads[0][0].endswith(".mov") and env.uploads[0][2] == "video/quicktime"


@pytest.mark.asyncio
async def test_captions_off_draws_no_text(env):
    env.install(make_job([item("SH1", caption="한 줄")], captions=False))

    await handler.process_rc3_cut("cut-1234567890")

    graph = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    assert "drawtext" not in graph


@pytest.mark.asyncio
async def test_caption_text_files_are_written_for_the_run_and_cleaned_up(env, monkeypatch):
    seen = {}
    real_run = handler._run_ffmpeg

    async def spy(args, total_sec, on_progress):
        graph = args[args.index("-filter_complex") + 1]
        path = graph.split("textfile=")[1].split(":expansion=none")[0]
        seen["path"] = path
        seen["text"] = open(path, encoding="utf-8").read()
        await real_run(args, total_sec, on_progress)

    monkeypatch.setattr(handler, "_run_ffmpeg", spy)
    env.install(make_job([item("SH1", caption="한 줄")]))

    await handler.process_rc3_cut("cut-1234567890")

    assert seen["text"] == "한 줄"
    assert not os.path.exists(seen["path"])  # the temp dir is removed afterwards


@pytest.mark.asyncio
async def test_a_missing_job_is_reported(env):
    env.install(make_job([item("SH1")]))
    env.queue.get_job = lambda job_id: _none()
    result = await handler.process_rc3_cut("nope")
    assert result["status"] == "error"


async def _none():
    return None


def test_the_clip_conversion_keeps_every_edit():
    clip = handler._to_cut_clip(
        item(
            "SH1",
            trim_in=1,
            trim_out=3,
            playback_rate=2,
            volume=0.5,
            fade_in=0.2,
            fade_out=0.3,
            caption="c",
            caption_cues=[{"start_sec": 1, "end_sec": 2, "text": "t"}],
        ),
        "/tmp/x.mp4",
        10.0,
        False,
    )
    assert clip == video_cut.CutClip(
        path="/tmp/x.mp4", source_duration=10.0, has_audio=False, trim_in=1, trim_out=3,
        playback_rate=2, volume=0.5, fade_in=0.2, fade_out=0.3, caption="c",
        cues=[video_cut.CaptionCue(1, 2, "t")],
    )


# --- #1044 step 7: music bed ---------------------------------------------------------------


def music_job(clips, track_id="trk-1", muted=()):
    job = make_job(clips)
    job.rc3_cut_music = {"track_id": track_id, "muted_shot_ids": list(muted)}
    return job


@pytest.fixture
def music_on(env, monkeypatch):
    # Merge (#1057): the real settings with the music gate on, since rc4's cut reads its own gates too.
    settings = handler.get_settings().model_copy(update={"rc3_cut_font_path": __file__, "rc3_music_enabled": True})
    monkeypatch.setattr(handler, "get_settings", lambda: settings)
    env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/music/trk-1.mp3"}}
    return env


@pytest.mark.asyncio
async def test_music_runs_measure_then_render_and_records_music(music_on):
    env = music_on
    env.install(music_job([item("SH1"), item("SH2")], muted=["SH2"]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    assert "k/music/trk-1.mp3" in env.downloads
    assert len(env.measure_runs) == 1 and len(env.ffmpeg_runs) == 1
    graph = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    assert "measured_I=-20.0" in graph
    assert env.runs.cut()["music"] == {"trackId": "trk-1", "mutedShotIds": ["SH2"]}


@pytest.mark.asyncio
async def test_music_over_several_graphs_is_laid_after_the_join(music_on):
    # Merge (#1057): rc4 renders a long cut in graphs; the bed goes over the joined cut, measured first.
    env = music_on
    shots = [f"SH{i}" for i in range(1, 26)]
    env.runs.clips = [clip_doc(s) for s in shots]
    env.runs.plan = {
        "status": "ready",
        "plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in shots]},
    }
    env.install(music_job([item(s) for s in shots], muted=["SH2"]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    outputs = [os.path.basename(args[-1]) for args, _ in env.ffmpeg_runs]
    assert outputs == ["segment_0.mp4", "segment_1.mp4", "joined.mp4", "cut.mp4"]
    for args, _ in env.ffmpeg_runs[:2]:
        assert "amix" not in args[args.index("-filter_complex") + 1]
    assert len(env.measure_runs) == 1 and env.measure_runs[0][-1] == "-"
    mix = env.ffmpeg_runs[-1][0]
    assert os.path.basename(mix[mix.index("-i") + 1]) == "joined.mp4"
    assert "measured_I=-20.0" in mix[mix.index("-filter_complex") + 1]
    assert mix[mix.index("-c:v") + 1] == "copy"
    assert env.runs.cut()["music"] == {"trackId": "trk-1", "mutedShotIds": ["SH2"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "track",
    [None, {"status": "running", "audioKey": "k/a.mp3"}, {"status": "completed"}],
)
async def test_a_foreign_or_unfinished_track_fails_invalid_request(music_on, track):
    env = music_on
    env.runs.tracks = {"trk-1": track} if track else {}
    env.install(music_job([item("SH1")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "failed"
    assert env.queue.failures[0][0] == "invalid_request"
    assert env.downloads == [] and env.uploads == [] and env.ffmpeg_runs == []


@pytest.mark.asyncio
async def test_gate_off_ignores_music(env):
    env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/a.mp3"}}
    env.install(music_job([item("SH1")]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    assert env.downloads == ["k/SH1-new.mp4"] and env.measure_runs == []
    assert "music" not in env.runs.cut()
    graph = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    assert "amix" not in graph

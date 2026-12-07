"""Phase 0 P0-4c (SR-12): the backend audio export and embed jobs read only what their user may read.

- Both submit routes: the project's owner or an admin (``require_project_access``), and every key the request names
  passes the video routes' rule (``may_read_video``, the port of ``mayReadVideo`` in ``src/lib/proxyReadAccess.ts``);
  the embed's dialogue hash is 64 lower-case hex characters. Nothing is created or queued for a refused request.
- Both workers check the same again with the job's user before their first read; a refused job reads nothing and fails
  with a fixed message.

An admin is one by ``mithrilUsers/{uid}``, never by the role the proxy forwards. Firestore and S3
are replaced; nothing leaves the process.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
import app.api.video_key_access as keys
from app.api.routes import audio_embed_jobs as embed_route
from app.api.routes import audio_export_jobs as export_route
from app.models.job import AudioEmbedJobSubmitRequest, AudioExportJobSubmitRequest, JobStatus
from app.workers.handlers import audio_embed_generation as embed_worker
from app.workers.handlers import audio_export_generation as export_worker

PROJECTS = {"p1": {"ownerId": "u1"}, "p2": {"ownerId": "u2"}, "legacy": {"ownerId": ""}, "px": {"ownerId": "x"}}
ADMINS = {"a1"}
OWNER = SimpleNamespace(uid="u1", role=None)
OTHER = SimpleNamespace(uid="u2", role="user")
ADMIN = SimpleNamespace(uid="a1", role=None)
FORGED = SimpleNamespace(uid="u9", role="admin")  # says admin, is not one
JOBS = {"sora_1_mine.mp4": ["p1"], "sora_2_theirs.mp4": ["p2"], "sora_3_both.mp4": ["p1", "p2"], "sora_4_odd.mp4": [None]}
HASH = "a" * 64
MINE = "mithril/p1/videos/c1.mp4"
THEIRS = "mithril/p2/videos/c1.mp4"


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(reads=[], admin_reads=[], job_reads=[], created=[], queued=[], fails=False)

    async def get_project(project_id):
        state.reads.append(project_id)
        if state.fails:
            raise RuntimeError("firestore down")
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    async def projects_of_video_file(name):
        state.job_reads.append(name)
        return list(JOBS.get(name, []))

    def job():
        return SimpleNamespace(id=f"j{len(state.created)}", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def create(request, uid):
        state.created.append((request.project_id, uid))
        return job()

    async def queue(job_id, api_key):
        state.queued.append(job_id)

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(keys, "projects_of_video_file", projects_of_video_file)
    queue_service = SimpleNamespace(create_audio_export_job=create, create_audio_embed_job=create)
    monkeypatch.setattr(export_route, "get_job_queue_service", lambda: queue_service)
    monkeypatch.setattr(embed_route, "get_job_queue_service", lambda: queue_service)
    import app.workers.tasks as tasks

    monkeypatch.setattr(tasks.process_audio_export_job, "kiq", queue)
    monkeypatch.setattr(tasks.process_audio_embed_job, "kiq", queue)
    return state


def export_request(project_id="p1", *videos):
    videos = videos or (MINE,)
    clips = [{"sceneIndex": 0, "clipIndex": i, "videoS3FileName": v, "voiceId": "v1"} for i, v in enumerate(videos)]
    return AudioExportJobSubmitRequest(project_id=project_id, clips=clips)


def embed_request(project_id="p1", video=MINE, cached=None, dialogue_hash=HASH, prewarm_only=False):
    return AudioEmbedJobSubmitRequest(
        project_id=project_id, scene_index=0, clip_index=0, variant="A", video_s3_file_name=video, dialogue="안녕",
        voice_id="v1", dialogue_hash=dialogue_hash, cached_audio_s3_key=cached, prewarm_only=prewarm_only,
    )


async def refused(call, code=403):
    with pytest.raises(HTTPException) as caught:
        await call
    assert caught.value.status_code == code
    return caught.value.detail


# --- the key rule (the port of keyAccess) -------------------------------------------------------------------------


@pytest.mark.parametrize("key,expected", [
    ("projects/p1/audio/x.mp3", ("project", "p1")),
    ("mithril/p1/videos/c1.mp4", ("project", "p1")),
    ("images/p1/a.png", ("project", "p1")),
    ("backgrounds/p1/bg/front.png", ("project", "p1")),
    ("props/p1/a.png", ("project", "p1")),
    ("refs/p1/a.png", ("project", "p1")),
    ("rc3/p1/a.json", ("project", "p1")),
    ("story-adaptation/p1/a.json", ("project", "p1")),
    ("video-splitter/p1/a.mp4", ("project", "p1")),
    ("mithril/rc3/p1/x.mp4", ("project", "p1")),
    ("mithril/story-splitter/inputs/p1/x.txt", ("project", "p1")),
    ("mithril/story-splitter/results/p1/x.json", ("project", "p1")),
    ("mithril/eval/frames/p1/x.png", ("project", "p1")),
    ("mithril/temp/video-frames/p1/x.png", ("project", "p1")),
    ("rc3-bible/projects/p1/x.json", ("project", "p1")),
    ("voice-bible/projects/p1/x.mp3", ("project", "p1")),
    ("tools/anime-bg/s/t/x.mp4", ("signed-in", None)),
    ("tools/anime-bg/s", ("admin", None)),
    ("tools/anime-bg/s/x.mp4", ("signed-in", None)),
    ("tools/other/s/x.mp4", ("admin", None)),
    ("rc3-bible/series/p1/x.json", ("admin", None)),
    ("elsewhere/projects/p1/x.json", ("admin", None)),
    ("rc3-bible/projects", ("invalid", None)),
    ("voice-bible/projects", ("invalid", None)),
    ("mithril/story-splitter/inputs", ("invalid", None)),
    ("mithril/eval/frames", ("invalid", None)),
    ("mithril/temp/video-frames", ("invalid", None)),
    ("sora_1_mine.mp4", ("video-file", "sora_1_mine.mp4")),
    ("notes.txt", ("admin", None)),
    ("mithril/temp/x.mp4", ("admin", None)),
    ("mithril/3d-screenshots/1-a.png", ("admin", None)),
    ("mithril/eval/other/p1/x", ("admin", None)),
    ("mithril/story-splitter/other/p1/x", ("admin", None)),
    ("elsewhere/p1/x.mp4", ("admin", None)),
    ("projects/p1", ("invalid", None)),
    ("projects/p 1/x.mp4", ("invalid", None)),
    ("mithril/rc3/p1", ("invalid", None)),
    ("", ("invalid", None)),
    ("mithril//p1/x", ("invalid", None)),
    ("mithril/p1/../p2/x.mp4", ("invalid", None)),
    ("mithril/p1/./x.mp4", ("invalid", None)),
    ("mithril/p1/a\\b.mp4", ("invalid", None)),
    ("mithril/p1/a\nb.mp4", ("invalid", None)),
    ("mithril/p1/a\x7fb.mp4", ("invalid", None)),
    ("x" * 260 + ".mp4", ("admin", None)),
])
def test_key_access_places_each_key_as_the_video_routes_do(key, expected):
    assert keys.key_access(key) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("user,key,expected", [
    (OWNER, MINE, True), (OTHER, MINE, False), (ADMIN, MINE, True), (FORGED, MINE, False),
    (OWNER, "mithril/legacy/x.mp4", False), (ADMIN, "mithril/legacy/x.mp4", True), (ADMIN, "mithril/missing/x.mp4", False),
    (OWNER, "sora_1_mine.mp4", True), (OTHER, "sora_1_mine.mp4", False), (OWNER, "sora_2_theirs.mp4", False),
    (OWNER, "sora_3_both.mp4", False), (ADMIN, "sora_3_both.mp4", True), (OWNER, "sora_4_odd.mp4", False),
    (OWNER, "sora_9_nojob.mp4", False), (ADMIN, "sora_9_nojob.mp4", True),
    (OWNER, "tools/anime-bg/s/t/x.mp4", False), (ADMIN, "tools/anime-bg/s/t/x.mp4", True),
    (OWNER, "mithril/temp/x.mp4", False), (ADMIN, "mithril/temp/x.mp4", True),
    (ADMIN, "mithril/p1/../p2/x.mp4", False), (OWNER, None, False), (OWNER, 7, False),
])
async def test_may_read_video_is_the_video_routes_rule(world, user, key, expected):
    assert await keys.may_read_video(user, key) is expected


@pytest.mark.asyncio
async def test_a_file_with_no_job_is_looked_up_once_and_an_admin_needs_no_job_lookup(world):
    assert await keys.may_read_video(OWNER, "sora_9_nojob.mp4") is False
    assert world.job_reads == ["sora_9_nojob.mp4"]
    world.job_reads.clear()
    assert await keys.may_read_video(ADMIN, "sora_9_nojob.mp4") is True
    assert world.job_reads == []


def test_the_refusal_carries_one_of_two_fixed_texts():
    assert str(keys.AudioJobRefused()) == "This job names a project or file its user may not use"
    assert str(keys.AudioJobRefused(invalid=True)) == "The dialogue hash is malformed"
    assert keys.AudioJobRefused(invalid=True).invalid is True and keys.AudioJobRefused().invalid is False


class _Query:
    """A Firestore stand-in that records the query and returns its documents unfiltered."""

    def __init__(self, calls, docs):
        self.calls, self.docs = calls, docs

    def collection(self, name):
        self.calls.append(("collection", name))
        return self

    def where(self, *, filter):
        self.calls.append(("where", filter.field_path, filter.op_string, filter.value))
        return self

    async def get(self):
        return [SimpleNamespace(to_dict=lambda d=d: d) for d in self.docs]


@pytest.mark.asyncio
async def test_projects_of_video_file_asks_job_queue_by_exact_file_name(monkeypatch):
    import app.services.firestore as firestore

    calls = []
    docs = [
        {"s3_file_name": "sora_1_mine.mp4", "project_id": "p1"},
        {"s3_file_name": "sora_1_mine.mp4", "project_id": "p3"},
        {"s3_file_name": "SORA_1_MINE.mp4", "project_id": "p2"},  # a store that matched loosely: dropped here
        None,  # a document with no data
    ]
    monkeypatch.setattr(firestore, "get_db", lambda: _Query(calls, docs))
    assert await keys.projects_of_video_file("sora_1_mine.mp4") == ["p1", "p3"]
    assert calls == [("collection", "job_queue"), ("where", "s3_file_name", "==", "sora_1_mine.mp4")]


# --- the export submit route ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_exports_their_own_files(world):
    response = await export_route.submit_audio_export_job(export_request("p1", MINE, "sora_1_mine.mp4", MINE), OWNER)
    assert response.job_id == "j1" and world.created == [("p1", "u1")] and world.queued == ["j1"]
    assert world.job_reads == ["sora_1_mine.mp4"]  # each distinct key once


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,videos,user", [
    ("p2", (MINE,), OWNER),  # another user's project
    ("p1", (THEIRS,), OWNER),  # the user's project, another project's video
    ("p1", (MINE, THEIRS), OWNER),  # one refused file refuses the whole job
    ("p1", ("sora_2_theirs.mp4",), OWNER),  # a root video of another project's job
    ("p1", ("sora_9_nojob.mp4",), OWNER),  # a root video with no job
    ("p1", ("tools/anime-bg/s/t/x.mp4",), OWNER),  # the anime-background tool's file: admins only
    ("p1", ("mithril/p1/../p2/videos/c1.mp4",), OWNER),  # a climbing key
    ("missing", (MINE,), OWNER),
    ("p2", (THEIRS,), FORGED),  # a forwarded admin role is not an admin
    ("legacy", (MINE,), OWNER),
])
async def test_an_export_of_what_the_user_may_not_read_is_refused_and_nothing_created(world, project_id, videos, user):
    detail = await refused(export_route.submit_audio_export_job(export_request(project_id, *videos), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can export these files"}
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_admin_exports_any_project(world):
    await export_route.submit_audio_export_job(export_request("p2", THEIRS, "sora_9_nojob.mp4", "tools/anime-bg/s/t/x.mp4"), ADMIN)
    assert world.created == [("p2", "a1")]


@pytest.mark.asyncio
async def test_more_than_200_clips_is_a_400_before_any_lookup(world):
    detail = await refused(export_route.submit_audio_export_job(export_request("p1", *([MINE] * 201)), OWNER), 400)
    assert detail == "At most 200 clips per export"
    assert world.reads == [] and world.created == []
    await export_route.submit_audio_export_job(export_request("p1", *([MINE] * 200)), OWNER)
    assert world.created == [("p1", "u1")]


@pytest.mark.asyncio
async def test_a_failed_lookup_creates_nothing(world):
    world.fails = True
    with pytest.raises(RuntimeError):
        await export_route.submit_audio_export_job(export_request(), OWNER)
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_export_refusal_is_logged_with_the_user_never_a_key(world, caplog):
    with caplog.at_level(logging.WARNING, logger=export_route.logger.name):
        await refused(export_route.submit_audio_export_job(export_request("p1", THEIRS), OWNER))
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["[AUDIO-EXPORT-API] refused (no access to the project or a file) user=u1"]


# --- the embed submit route ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_embeds_into_their_own_clip_with_their_own_cached_audio(world):
    await embed_route.submit_audio_embed_job(embed_request(cached=f"projects/p1/audio-embed/tts-cache/{HASH}.mp3"), OWNER)
    assert world.created == [("p1", "u1")] and world.queued == ["j1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("extra,user", [
    ({"project_id": "p2"}, OWNER),
    ({"video": THEIRS}, OWNER),
    ({"cached": f"projects/p2/audio-embed/tts-cache/{HASH}.mp3"}, OWNER),
    ({"video": "sora_2_theirs.mp4"}, OWNER),
    ({"video": "tools/anime-bg/s/t/x.mp4"}, OWNER),
    ({"project_id": "p2", "video": None, "prewarm_only": True}, OWNER),
    ({}, OTHER),
    ({"project_id": "p2", "video": THEIRS}, FORGED),
])
async def test_an_embed_of_what_the_user_may_not_read_is_refused_and_nothing_created(world, extra, user):
    detail = await refused(embed_route.submit_audio_embed_job(embed_request(**extra), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can embed these files"}
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("dialogue_hash", ["A" * 64, "a" * 63, "a" * 65, "../" + "a" * 61, "g" * 64, ""])
async def test_a_malformed_dialogue_hash_is_a_422_before_any_lookup(world, dialogue_hash):
    detail = await refused(embed_route.submit_audio_embed_job(embed_request(dialogue_hash=dialogue_hash), OWNER), 422)
    assert detail == {"code": "invalid_dialogue_hash", "message": "The dialogue hash is malformed"}
    assert world.reads == [] and world.created == []


@pytest.mark.asyncio
async def test_an_admin_embeds_into_any_project_and_a_prewarm_needs_only_the_project(world):
    await embed_route.submit_audio_embed_job(embed_request("p2", video=THEIRS), ADMIN)
    await embed_route.submit_audio_embed_job(embed_request(video=None, prewarm_only=True), OWNER)
    assert world.created == [("p2", "a1"), ("p1", "u1")]


@pytest.mark.asyncio
async def test_an_embed_refusal_is_logged_with_the_user_never_a_key(world, caplog):
    with caplog.at_level(logging.WARNING, logger=embed_route.logger.name):
        await refused(embed_route.submit_audio_embed_job(embed_request(video=THEIRS), OWNER))
        await refused(embed_route.submit_audio_embed_job(embed_request(dialogue_hash="x"), OWNER), 422)
    assert [r.getMessage() for r in caplog.records] == [
        "[AUDIO-EMBED-API] refused (no access to the project or a file) user=u1",
        "[AUDIO-EMBED-API] refused (malformed hash) user=u1",
    ]


# --- the workers check again before their first read ---------------------------------------------------------------


def worker_world(monkeypatch, module, job, state):
    async def get_job(job_id):
        return job

    async def update_job(job_id, **fields):
        state.updates.append(fields)

    async def update_job_status(job_id, status, **fields):
        state.statuses.append((status, fields))

    svc = SimpleNamespace(get_job=get_job, update_job=update_job, update_job_status=update_job_status)
    monkeypatch.setattr(module, "get_job_queue_service", lambda: svc)


class Stop(Exception):
    """Stops a worker at its first read once the test has seen it."""


@pytest.mark.asyncio
async def test_the_export_worker_reads_nothing_for_a_job_its_user_may_not_read(world, monkeypatch):
    state = SimpleNamespace(updates=[], statuses=[], downloads=[])
    job = SimpleNamespace(id="j1", user_id="u1", project_id="p1", cancellation_requested=False,
                          audio_export_clips=[{"sceneIndex": 0, "clipIndex": 0, "videoS3FileName": THEIRS}])
    worker_world(monkeypatch, export_worker, job, state)

    async def download(key, path):
        state.downloads.append(key)

    monkeypatch.setattr(export_worker, "_download_s3_object", download)
    result = await export_worker.process_audio_export_generation("j1", "w1")
    assert result["status"] == "failed" and state.downloads == []
    status, fields = state.statuses[-1]
    assert status == JobStatus.FAILED and fields["error_message"] == "This job names a project or file its user may not use"
    assert fields["error_code"] == "invalid_request" and fields["error_retryable"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["p1", "px", "legacy"])
async def test_a_job_with_no_user_is_nobody_s_in_both_workers(world, monkeypatch, project_id):
    state = SimpleNamespace(updates=[], statuses=[], downloads=[])

    async def download(key, path):
        state.downloads.append(key)

    export_job = SimpleNamespace(id="j1", user_id=None, project_id=project_id, cancellation_requested=False,
                                 audio_export_clips=[{"sceneIndex": 0, "clipIndex": 0, "videoS3FileName": f"mithril/{project_id}/v.mp4"}])
    worker_world(monkeypatch, export_worker, export_job, state)
    monkeypatch.setattr(export_worker, "_download_s3_object", download)
    assert (await export_worker.process_audio_export_generation("j1", "w1"))["status"] == "failed"
    embed_job = SimpleNamespace(id="j2", user_id=None, project_id=project_id, cancellation_requested=False,
                                audio_embed_video_s3_file_name=f"mithril/{project_id}/v.mp4", audio_embed_cached_audio_s3_key=None,
                                audio_embed_dialogue_hash=HASH, audio_embed_prewarm_only=False,
                                audio_embed_scene_index=0, audio_embed_clip_index=0, audio_embed_variant="A")
    worker_world(monkeypatch, embed_worker, embed_job, state)
    monkeypatch.setattr(embed_worker, "download_s3_object", download)
    assert (await embed_worker.process_audio_embed_generation("j2", "w1"))["status"] == "failed"
    assert state.downloads == []
    assert all(f["error_code"] == "invalid_request" and f["error_retryable"] is False for _, f in state.statuses)


@pytest.mark.asyncio
async def test_the_export_worker_reads_an_allowed_job_s_files(world, monkeypatch):
    state = SimpleNamespace(updates=[], statuses=[], downloads=[])
    job = SimpleNamespace(id="j1", user_id="u1", project_id="p1", cancellation_requested=False,
                          audio_export_clips=[{"sceneIndex": 0, "clipIndex": 0, "videoS3FileName": MINE}])
    worker_world(monkeypatch, export_worker, job, state)

    async def download(key, path):
        state.downloads.append(key)
        raise Stop("stop at the first read")

    monkeypatch.setattr(export_worker, "_download_s3_object", download)
    await export_worker.process_audio_export_generation("j1", "w1")
    assert state.downloads == [MINE]


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"audio_embed_video_s3_file_name": THEIRS},
    {"audio_embed_cached_audio_s3_key": f"projects/p2/audio-embed/tts-cache/{HASH}.mp3"},
    {"project_id": "p2"},
    {"audio_embed_dialogue_hash": "../x"},
    {"audio_embed_prewarm_only": True, "project_id": "p2"},
])
async def test_the_embed_worker_reads_nothing_for_a_job_its_user_may_not_read(world, monkeypatch, fields):
    state = SimpleNamespace(updates=[], statuses=[], downloads=[], cache_reads=[])
    job = SimpleNamespace(id="j1", user_id="u1", project_id="p1", cancellation_requested=False,
                          audio_embed_video_s3_file_name=MINE, audio_embed_cached_audio_s3_key=None,
                          audio_embed_dialogue_hash=HASH, audio_embed_prewarm_only=False,
                          audio_embed_scene_index=0, audio_embed_clip_index=0, audio_embed_variant="A")
    for name, value in fields.items():
        setattr(job, name, value)
    worker_world(monkeypatch, embed_worker, job, state)

    async def download(key, path):
        state.downloads.append(key)

    async def cache(*args, **kwargs):
        state.cache_reads.append(args)
        return False

    monkeypatch.setattr(embed_worker, "download_s3_object", download)
    monkeypatch.setattr(embed_worker, "try_download_tts_cache", cache)
    monkeypatch.setattr(embed_worker, "await_tts_cache", cache)
    result = await embed_worker.process_audio_embed_generation("j1", "w1")
    assert result["status"] == "failed" and state.downloads == [] and state.cache_reads == []
    status, recorded = state.statuses[-1]
    assert status == JobStatus.FAILED
    assert recorded["error_code"] == "invalid_request" and recorded["error_retryable"] is False
    assert recorded["error_message"] in ("This job names a project or file its user may not use", "The dialogue hash is malformed")


@pytest.mark.asyncio
async def test_the_embed_worker_reads_an_allowed_job_s_video(world, monkeypatch):
    state = SimpleNamespace(updates=[], statuses=[], downloads=[])
    job = SimpleNamespace(id="j1", user_id="u1", project_id="p1", cancellation_requested=False,
                          audio_embed_video_s3_file_name=MINE, audio_embed_cached_audio_s3_key=None,
                          audio_embed_dialogue_hash=HASH, audio_embed_prewarm_only=False,
                          audio_embed_scene_index=0, audio_embed_clip_index=0, audio_embed_variant="A")
    worker_world(monkeypatch, embed_worker, job, state)

    async def download(key, path):
        state.downloads.append(key)
        raise Stop("stop at the first read")

    monkeypatch.setattr(embed_worker, "download_s3_object", download)
    await embed_worker.process_audio_embed_generation("j1", "w1")
    assert state.downloads == [MINE]



# --- status and cancel: only the job's submitter (Phase 0 close-out; pre-existing checks, untested until now) --------


def _stored_job(job_id, user_id, status=JobStatus.GENERATING):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=job_id, user_id=user_id, project_id="p1", status=status, progress=10, error_code=None, error_message=None,
        error_retryable=None, created_at=now, updated_at=now, completed_at=None, audio_export_url=None,
        audio_export_clips=[], audio_export_completed_count=0, audio_embed_scene_index=0, audio_embed_clip_index=0,
        audio_embed_variant="A", audio_embed_muxed_s3_file_name=None, audio_embed_result_audio_s3_key=None,
        audio_embed_dialogue_hash=HASH, audio_embed_cache_hit=False,
    )


@pytest.fixture
def submitted(monkeypatch):
    state = SimpleNamespace(gets=[], marked=[])
    jobs = {"j-mine": _stored_job("j-mine", "u1")}

    async def get_job(job_id):
        state.gets.append(job_id)
        return jobs.get(job_id)

    async def mark_cancellation_requested(job_id):
        state.marked.append(job_id)
        return True

    queue_service = SimpleNamespace(get_job=get_job, mark_cancellation_requested=mark_cancellation_requested)
    monkeypatch.setattr(export_route, "get_job_queue_service", lambda: queue_service)
    monkeypatch.setattr(embed_route, "get_job_queue_service", lambda: queue_service)
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [export_route.cancel_audio_export_job, embed_route.cancel_audio_embed_job])
async def test_only_the_submitter_cancels_an_audio_job(submitted, cancel):
    detail = await refused(cancel("j-mine", OTHER))
    assert detail == "You do not have access to this job"
    assert await refused(cancel("j-mine", ADMIN)) == detail  # these routes have no admin rule: the submitter only
    assert submitted.marked == []
    assert await cancel("j-mine", OWNER) == {"message": "Cancellation requested"}
    assert submitted.marked == ["j-mine"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [export_route.get_audio_export_job_status, embed_route.get_audio_embed_job_status])
async def test_only_the_submitter_reads_an_audio_job_s_status(submitted, status):
    detail = await refused(status("j-mine", OTHER))
    assert detail == "You do not have access to this job"
    assert await refused(status("j-mine", FORGED)) == detail
    reply = await status("j-mine", OWNER)
    assert reply.job_id == "j-mine" and reply.status == JobStatus.GENERATING

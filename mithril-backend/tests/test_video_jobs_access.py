"""Phase 0 P0-4d (SR-13, SR-14, SR-15): the video assemble, splitter and inpaint jobs read only what their user may read.

- Each submit route: the project's owner or an admin (``require_project_access``); a source URL only on the videos CDN
  with a key under the job's project (or a root-level generated video the user may read, ``may_read_video``); a
  restyle job by ID only a ``video_restyle`` job on the same project; a ``gs://`` URI only the form the signed-upload
  route derives for that project. Nothing is created or queued for a refused request.
- Each worker checks the same again with the job's user before its first read, fetches only addresses the server
  builds from checked keys, and records a refusal as ``invalid_request``, not retryable.

Firestore, S3, GCS, Vertex and HTTP are replaced; nothing leaves the process.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
import app.api.video_job_access as vja
import app.api.video_key_access as keys
from app.api.routes import video_assemble_jobs as assemble_route
from app.api.routes import video_inpaint_jobs as inpaint_route
from app.api.routes import video_splitter_jobs as splitter_route
from app.config import get_settings
from app.models.job import (
    JobStatus,
    JobType,
    VideoAssembleJobSubmitRequest,
    VideoInpaintSignedUrlRequest,
    VideoInpaintSubmitRequest,
    VideoSplitterJobSubmitRequest,
)
from app.workers.handlers import video_assemble_generation as assemble_worker
from app.workers.handlers import video_inpaint_generation as inpaint_worker
from app.workers.handlers import video_splitter_generation as splitter_worker

CDN = "cdn.example.net"
BUCKET = "inpaint-in"
UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
PROJECTS = {"p1": {"ownerId": "u1"}, "p2": {"ownerId": "u2"}, "p3": {"ownerId": "u1"}, "legacy": {"ownerId": ""},
            "px": {"ownerId": "x"}}
ADMINS = {"a1"}
OWNER = SimpleNamespace(uid="u1", role=None)
OTHER = SimpleNamespace(uid="u2", role="user")
ADMIN = SimpleNamespace(uid="a1", role=None)
FORGED = SimpleNamespace(uid="u9", role="admin")  # says admin, is not one
VIDEO_FILES = {"seedance_1_mine.mp4": ["p1"], "seedance_2_theirs.mp4": ["p2"]}
SOURCE = f"https://{CDN}/projects/p1/source_clips/{UUID}.mp4"  # what the splitter's presign route hands out
AUDIO = f"https://{CDN}/video-splitter/p1/s1/audio.m4a"  # what the splitter job writes
CLIP = f"https://{CDN}/seedance_1_mine.mp4"  # a generated clip (a trailer card's video)
GS_VIDEO = f"gs://{BUCKET}/video-inpaint/p1/video/{UUID}_clip.mp4"
GS_MASK = f"gs://{BUCKET}/video-inpaint/p1/mask/{UUID}_mask.png"
REFUSED = "This job names a project, job or file its user may not use"


def restyle(job_id="r1", project_id="p1", s3_file_name="seedance_1_mine.mp4", type=JobType.VIDEO_RESTYLE, **extra):
    fields = dict(id=job_id, type=type, project_id=project_id, s3_file_name=s3_file_name, status=JobStatus.COMPLETED,
                  scene_index=0, clip_index=0, video_url=f"https://elsewhere.example/{job_id}.mp4", user_id="u1")
    fields.update(extra)
    return SimpleNamespace(**fields)


RESTYLE = {"r1": restyle(), "r2": restyle("r2", clip_index=1), "rp2": restyle("rp2", "p2"),
           "rimg": restyle("rimg", type=JobType.IMAGE), "rp3": restyle("rp3", "p3"),
           "rpx": restyle("rpx", "px")}


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(reads=[], job_reads=[], file_reads=[], created=[], queued=[], signed=[])

    async def get_project(project_id):
        state.reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        return uid in ADMINS

    async def projects_of_video_file(name):
        state.file_reads.append(name)
        return list(VIDEO_FILES.get(name, []))

    async def get_job(job_id):
        state.job_reads.append(job_id)
        return RESTYLE.get(job_id)

    async def create(request, uid):
        state.created.append((request.project_id, uid))
        return SimpleNamespace(id="j1", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def queue(*args):
        state.queued.append(args)

    async def sign(**kwargs):
        state.signed.append(kwargs["blob_name"])
        return "https://signed.example/x", f"gs://{kwargs['bucket_name']}/{kwargs['blob_name']}"

    settings = get_settings()
    monkeypatch.setattr(settings, "cloudfront_domain", CDN)
    monkeypatch.setattr(settings, "gcs_input_bucket", BUCKET)
    monkeypatch.setattr(settings, "vertex_service_account_json", "{}")
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(keys, "projects_of_video_file", projects_of_video_file)
    service = SimpleNamespace(get_job=get_job, create_video_assemble_job=create, create_video_splitter_job=create,
                              create_video_inpaint_job=create)
    for module in (assemble_route, splitter_route, inpaint_route):
        monkeypatch.setattr(module, "get_job_queue_service", lambda: service)
    import app.workers.tasks as tasks

    for task in ("process_video_assemble_job", "process_video_splitter_job", "process_video_inpaint_job"):
        monkeypatch.setattr(getattr(tasks, task), "kiq", queue)
    monkeypatch.setattr(inpaint_route.vertex_inpaint, "generate_signed_upload_url", sign)
    return state


async def refused(call, code=403):
    with pytest.raises(HTTPException) as caught:
        await call
    assert caught.value.status_code == code
    return caught.value.detail


# --- the rules -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("url,key", [
    (SOURCE, f"projects/p1/source_clips/{UUID}.mp4"),
    (AUDIO, "video-splitter/p1/s1/audio.m4a"),
    (CLIP, "seedance_1_mine.mp4"),
    (f"https://CDN.Example.NET/projects/p1/a.mp4", "projects/p1/a.mp4"),
    (f"https://{CDN}/projects/p1/a%20b.mp4", "projects/p1/a b.mp4"),
    (f"https://{CDN}/projects/p1/a%2520b.mp4", "projects/p1/a%20b.mp4"),  # decoded once, as S3 behind the CDN
    (f"https://{CDN}/projects/p1/%ED%95%9C.mp4", "projects/p1/한.mp4"),
])
def test_source_key_reads_an_address_on_the_videos_cdn(world, url, key):
    assert vja.source_key(url) == key


@pytest.mark.parametrize("url", [
    "http://cdn.example.net/projects/p1/a.mp4",
    "https://evil.example/projects/p1/a.mp4",
    "https://cdn.example.net.evil.example/projects/p1/a.mp4",
    "https://169.254.169.254/latest/meta-data",
    "https://user@cdn.example.net/projects/p1/a.mp4",
    "https://user:pw@cdn.example.net/projects/p1/a.mp4",
    "https://cdn.example.net:8443/projects/p1/a.mp4",
    "https://cdn.example.net:x/projects/p1/a.mp4",
    "https://cdn.example.net/projects/p1/a.mp4?x=1",
    "https://cdn.example.net/projects/p1/a.mp4?",
    "https://cdn.example.net/projects/p1/a.mp4#f",
    "https://cdn.example.net/projects/p1/a.mp4#",
    "https://cdn.example.net/",
    "https://cdn.example.net",
    "https://cdn.example.net/projects%2Fp2/a.mp4",
    "https://cdn.example.net/projects/p1%5c..%5cp2/a.mp4",
    "https://cdn.example.net/projects/p1/%zz.mp4",
    "https://cdn.example.net/projects/p1/%ff.mp4",
    "https://cdn.example.net/projects/p1/a\n.mp4",
    "s3://bucket/projects/p1/a.mp4",
    "projects/p1/a.mp4",
    "",
    None,
    7,
])
def test_source_key_refuses_every_other_address(world, url):
    assert vja.source_key(url) is None


@pytest.mark.parametrize("domain", ["", "  ", "https://", "https:///x"])
def test_source_key_refuses_everything_without_a_configured_cdn(world, monkeypatch, domain):
    monkeypatch.setattr(get_settings(), "cloudfront_domain", domain)
    assert vja.source_key(SOURCE) is None
    assert vja.source_key("https:///projects/p1/a.mp4") is None
    assert vja.source_key("https://x/projects/p1/a.mp4") is None
    assert vja.source_key("https://none/projects/p1/a.mp4") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["", "  ", "https://", "https:///x"])
async def test_no_cdn_host_refuses_every_server_built_address(world, monkeypatch, domain):
    """P4d-R1-L1: with no videos CDN host, no address is built (never a placeholder host), for any source."""
    monkeypatch.setattr(get_settings(), "cloudfront_domain", domain)
    with pytest.raises(vja.VideoJobRefused):
        vja.source_url("seedance_1_mine.mp4")
    with pytest.raises(vja.VideoJobRefused):
        vja.restyle_source(RESTYLE["r1"], "p1")
    with pytest.raises(vja.VideoJobRefused):
        await vja.check_source(OWNER, "p1", SOURCE)


def test_an_address_with_no_host_is_never_the_cdn(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudfront_domain", "x")
    assert vja.source_key("https://x/projects/p1/a.mp4") == "projects/p1/a.mp4"
    assert vja.source_key("https:///projects/p1/a.mp4") is None


def test_source_url_is_built_from_the_key_escaped_once(world, monkeypatch):
    assert vja.source_url("projects/p1/a b%.mp4") == f"https://{CDN}/projects/p1/a%20b%25.mp4"
    assert vja.source_key(vja.source_url("projects/p1/a b%.mp4")) == "projects/p1/a b%.mp4"
    monkeypatch.setattr(get_settings(), "cloudfront_domain", f"https://{CDN}/")
    assert vja.source_url("x.mp4") == f"https://{CDN}/x.mp4"


@pytest.mark.asyncio
@pytest.mark.parametrize("user,key,expected", [
    (OWNER, "projects/p1/a.mp4", True), (OWNER, "video-splitter/p1/s/audio.m4a", True),
    (OWNER, "projects/p3/a.mp4", False),  # the user's other project: not this job's
    (ADMIN, "projects/p2/a.mp4", False), (OWNER, "projects/p2/a.mp4", False),
    (OWNER, "seedance_1_mine.mp4", True), (OWNER, "seedance_2_theirs.mp4", False), (OWNER, "seedance_9_nojob.mp4", False),
    (ADMIN, "seedance_9_nojob.mp4", True), (OTHER, "seedance_1_mine.mp4", False),
    (OWNER, "tools/anime-bg/s/t/x.mp4", False), (ADMIN, "mithril/temp/x.mp4", False),
    (OWNER, "projects/p1/../p2/a.mp4", False), (OWNER, "projects/p1", False), (OWNER, None, False),
])
async def test_may_use_key_is_the_job_s_project_or_a_generated_clip_the_user_may_read(world, user, key, expected):
    assert await vja.may_use_key(user, "p1", key) is expected


@pytest.mark.parametrize("uri,folder,expected", [
    (GS_VIDEO, "video", True), (GS_MASK, "mask", True),
    (GS_VIDEO, "mask", False), (GS_MASK, "video", False),
    (f"gs://{BUCKET}/video-inpaint/p2/video/{UUID}_clip.mp4", "video", False),
    (f"gs://other/video-inpaint/p1/video/{UUID}_clip.mp4", "video", False),
    (f"gs://{BUCKET}x/video-inpaint/p1/video/{UUID}_clip.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/{UUID}_a/b.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/clip.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/{UUID}_", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/{UUID.upper()}_clip.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/../../p2/video/{UUID}_c.mp4", "video", False),
    (f"gs://{BUCKET}/other/p1/video/{UUID}_clip.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/{UUID}_a\\b.mp4", "video", False),
    (f"gs://{BUCKET}/video-inpaint/p1/video/{UUID}_a\nb.mp4", "video", False),
    (f"gs://{BUCKET}//video-inpaint/p1/video/{UUID}_clip.mp4", "video", False),
    (f"https://{BUCKET}/video-inpaint/p1/video/{UUID}_clip.mp4", "video", False),
    (None, "video", False),
])
def test_gcs_upload_ok_accepts_only_the_uri_derived_for_the_project(world, uri, folder, expected):
    assert vja.gcs_upload_ok(uri, "p1", folder) is expected


def test_gcs_upload_ok_refuses_everything_without_an_input_bucket(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "gcs_input_bucket", "")
    assert vja.gcs_upload_ok("gs:///video-inpaint/p1/video/" + UUID + "_c.mp4", "p1", "video") is False


@pytest.mark.parametrize("name,expected", [
    ("clip.mp4", True), ("mask.png", True), ("a", True), ("내 영상 (1).mov", True), ("x" * 255, True),
    ("", False), (".", False), ("..", False), ("a/b.mp4", False), ("../x", False), ("a\\b", False),
    ("a\nb", False), ("a\x00b", False), ("x" * 256, False), (None, False),
])
def test_upload_name_ok(name, expected):
    assert vja.upload_name_ok(name) is expected


def test_restyle_rules():
    assert vja.restyle_ids_ok(["r1", "a-B_9", "x" * 128]) and vja.restyle_ids_ok([])
    for bad in (["a/b"], [""], ["x" * 129], [7], ["a.b"], ["r1", "../x"]):
        assert not vja.restyle_ids_ok(bad)
    vja.check_restyle_job(RESTYLE["r1"], "p1")
    for job in (None, RESTYLE["rp2"], RESTYLE["rimg"], RESTYLE["rp3"]):
        with pytest.raises(vja.VideoJobRefused):
            vja.check_restyle_job(job, "p1")


def test_restyle_source_is_built_from_the_job_s_own_file(world):
    assert vja.restyle_source(RESTYLE["r1"], "p1") == f"https://{CDN}/seedance_1_mine.mp4"
    assert vja.restyle_source(restyle(s3_file_name="projects/p1/r/x.mp4"), "p1") == f"https://{CDN}/projects/p1/r/x.mp4"
    for job in (restyle(s3_file_name=None), restyle(s3_file_name="projects/p2/x.mp4"), restyle(s3_file_name="mithril/temp/x"),
                restyle(s3_file_name="a/../b.mp4"), RESTYLE["rp2"]):
        with pytest.raises(vja.VideoJobRefused):
            vja.restyle_source(job, "p1")


def test_the_refusal_carries_one_fixed_text():
    assert str(vja.VideoJobRefused()) == REFUSED


@pytest.mark.asyncio
async def test_check_source_needs_the_project_first(world):
    assert await vja.check_source(OWNER, "p1", SOURCE) == SOURCE
    with pytest.raises(vja.VideoJobRefused):
        await vja.check_source(OTHER, "p1", SOURCE)
    with pytest.raises(vja.VideoJobRefused):
        await vja.check_source(FORGED, "p1", SOURCE)
    with pytest.raises(vja.VideoJobRefused):
        await vja.check_source(OWNER, "legacy", f"https://{CDN}/projects/legacy/a.mp4")
    assert await vja.check_source(ADMIN, "p2", f"https://{CDN}/projects/p2/a.mp4") == f"https://{CDN}/projects/p2/a.mp4"


# --- SR-13: the assemble route ---------------------------------------------------------------------------------------


def assemble_request(project_id="p1", ids=("r1", "r2"), audio_url=AUDIO):
    return VideoAssembleJobSubmitRequest(project_id=project_id, restyle_job_ids=list(ids), audio_url=audio_url)


@pytest.mark.asyncio
@pytest.mark.parametrize("audio_url", [AUDIO, None])
async def test_the_owner_assembles_their_own_restyle_jobs(world, audio_url):
    response = await assemble_route.submit_assemble_job(assemble_request(audio_url=audio_url), OWNER)
    assert response.job_id == "j1" and world.created == [("p1", "u1")] and world.queued == [("j1",)]
    assert world.job_reads == ["r1", "r2"]


@pytest.mark.asyncio
async def test_an_admin_assembles_another_project_s_jobs(world):
    await assemble_route.submit_assemble_job(assemble_request("p2", ("rp2",), f"https://{CDN}/video-splitter/p2/s/a.m4a"), ADMIN)
    assert world.created == [("p2", "a1")]


@pytest.mark.asyncio
@pytest.mark.parametrize("user,request_args", [
    (OTHER, {}),  # not the project's
    (FORGED, {}),
    (OTHER, {"audio_url": None}),  # not the project's, and no audio whose check would refuse it too (close-out RM115)
    (FORGED, {"audio_url": None}),
    (OWNER, {"ids": ("r1", "rp2")}),  # another user's restyle job, by ID
    (OWNER, {"ids": ("rp3",)}),  # the user's own job, on another project
    (OWNER, {"ids": ("rimg",)}),  # not a restyle job
    (OWNER, {"ids": ("missing",)}),
    (OWNER, {"ids": ("r1/../rp2",)}),  # not an ID
    (OWNER, {"audio_url": "https://evil.example/a.m4a"}),
    (OWNER, {"audio_url": "http://169.254.169.254/latest"}),
    (OWNER, {"audio_url": f"https://{CDN}/video-splitter/p2/s/audio.m4a"}),  # another project's audio
    (OWNER, {"audio_url": f"https://{CDN}/projects/p3/a.m4a"}),  # the user's other project
    (OWNER, {"project_id": "legacy"}),  # a project with no owner
])
async def test_an_assemble_of_what_the_user_may_not_read_is_refused_and_nothing_created(world, user, request_args):
    args = {"ids": ("r1",), **request_args}
    detail = await refused(assemble_route.submit_assemble_job(assemble_request(**args), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can assemble these files"}
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_malformed_id_is_refused_before_any_read(world):
    await refused(assemble_route.submit_assemble_job(assemble_request(ids=("r1", "a/b")), OWNER))
    assert world.reads == [] and world.job_reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 201])
async def test_an_assemble_of_no_or_more_than_200_jobs_is_a_400_before_any_lookup(world, count):
    detail = await refused(assemble_route.submit_assemble_job(assemble_request(ids=["r1"] * count), OWNER), 400)
    assert detail == "restyle_job_ids must name 1 to 200 jobs"
    assert world.reads == [] and world.job_reads == [] and world.created == []


@pytest.mark.asyncio
async def test_200_jobs_are_accepted_and_each_distinct_job_is_read_once(world):
    await assemble_route.submit_assemble_job(assemble_request(ids=["r1", "r2"] * 100), OWNER)
    assert world.job_reads == ["r1", "r2"] and world.created == [("p1", "u1")]


@pytest.mark.asyncio
async def test_an_assemble_refusal_is_logged_with_the_user_never_a_key(world, caplog):
    with caplog.at_level(logging.WARNING, logger=assemble_route.logger.name):
        await refused(assemble_route.submit_assemble_job(assemble_request(audio_url="https://evil.example/secret"), OWNER))
    assert [r.getMessage() for r in caplog.records] == [
        "[VIDEO-ASSEMBLE-API] refused (no access to the project, a job or a file) user=u1"
    ]


# --- SR-14: the splitter route ---------------------------------------------------------------------------------------


def splitter_request(project_id="p1", url=SOURCE):
    return VideoSplitterJobSubmitRequest(project_id=project_id, s3_video_url=url, aspect_ratio="16:9")


@pytest.mark.asyncio
async def test_the_owner_splits_the_clip_the_presign_route_gave_them(world):
    await splitter_route.submit_video_splitter_job(splitter_request(), OWNER)
    assert world.created == [("p1", "u1")] and world.queued == [("j1", SOURCE, None)]


@pytest.mark.asyncio
@pytest.mark.parametrize("user,project_id,url", [
    (OTHER, "p1", SOURCE),
    (FORGED, "p1", SOURCE),
    (OWNER, "p1", "https://evil.example/x.mp4"),
    (OWNER, "p1", "https://169.254.169.254/latest/meta-data"),
    (OWNER, "p1", "http://localhost:8000/api/v1/x"),
    (OWNER, "p1", f"https://{CDN}/projects/p2/source_clips/{UUID}.mp4"),
    (OWNER, "p1", f"https://{CDN}/seedance_2_theirs.mp4"),
    (OWNER, "p1", f"https://{CDN}/tools/anime-bg/s/t/x.mp4"),
    (OWNER, "p1", f"https://{CDN}/projects/p1/../p2/x.mp4"),
    (OWNER, "p2", f"https://{CDN}/projects/p2/source_clips/{UUID}.mp4"),
])
async def test_a_split_of_what_the_user_may_not_read_is_refused_and_nothing_created(world, user, project_id, url):
    detail = await refused(splitter_route.submit_video_splitter_job(splitter_request(project_id, url), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can split this video"}
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_split_refusal_is_logged_with_the_user_never_a_url(world, caplog):
    with caplog.at_level(logging.WARNING, logger=splitter_route.logger.name):
        await refused(splitter_route.submit_video_splitter_job(splitter_request(url="https://evil.example/secret"), OWNER))
    assert [r.getMessage() for r in caplog.records] == [
        "[VIDEO-SPLITTER-API] refused (no access to the project or the file) user=u1"
    ]


# --- SR-15: the inpaint routes ---------------------------------------------------------------------------------------


def inpaint_request(project_id="p1", video=GS_VIDEO, s3=None, mask=GS_MASK):
    return VideoInpaintSubmitRequest(project_id=project_id, video_gcs_uri=video, s3_video_url=s3, mask_gcs_uri=mask,
                                     prompt="a hat")


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [{}, {"video": None, "s3": CLIP}, {"video": None, "s3": SOURCE}])
async def test_the_owner_inpaints_their_own_upload_or_clip(world, args):
    await inpaint_route.submit_inpaint_job(inpaint_request(**args), OWNER)
    assert world.created == [("p1", "u1")] and world.queued == [("j1",)]


@pytest.mark.asyncio
@pytest.mark.parametrize("user,args", [
    (OTHER, {}),
    (FORGED, {}),
    (OWNER, {"video": f"gs://{BUCKET}/video-inpaint/p2/video/{UUID}_clip.mp4"}),
    (OWNER, {"video": "gs://someone-elses-bucket/secret.mp4"}),
    (OWNER, {"video": GS_MASK}),
    (OWNER, {"mask": f"gs://{BUCKET}/video-inpaint/p2/mask/{UUID}_mask.png"}),
    (OWNER, {"mask": "gs://someone-elses-bucket/m.png"}),
    (OWNER, {"mask": GS_VIDEO}),
    (OWNER, {"video": None, "s3": "https://evil.example/x.mp4"}),
    (OWNER, {"video": None, "s3": f"https://{CDN}/seedance_2_theirs.mp4"}),
    (OWNER, {"video": None, "s3": f"https://{CDN}/projects/p2/x.mp4"}),
    (ADMIN, {"project_id": "p1", "video": None, "s3": f"https://{CDN}/projects/p2/x.mp4"}),
])
async def test_an_inpaint_of_what_the_user_may_not_read_is_refused_and_nothing_created(world, user, args):
    detail = await refused(inpaint_route.submit_inpaint_job(inpaint_request(**args), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can edit this video"}
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_inpaint_refusal_is_logged_with_the_user_never_a_uri(world, caplog):
    with caplog.at_level(logging.WARNING, logger=inpaint_route.logger.name):
        await refused(inpaint_route.submit_inpaint_job(inpaint_request(mask="gs://secret/m.png"), OWNER))
    assert [r.getMessage() for r in caplog.records] == [
        "[VIDEO-INPAINT-API] refused (no access to the project or a file) user=u1"
    ]


def signed_request(project_id="p1", name="clip.mp4", file_type="video"):
    return VideoInpaintSignedUrlRequest(project_id=project_id, file_name=name, content_type="video/mp4", file_type=file_type)


@pytest.mark.asyncio
async def test_the_owner_gets_an_upload_url_under_their_project_and_its_uri_passes_the_submit_rule(world):
    response = await inpaint_route.get_signed_upload_url(signed_request(), OWNER)
    assert world.signed[0].startswith("video-inpaint/p1/video/") and world.signed[0].endswith("_clip.mp4")
    assert vja.gcs_upload_ok(response.gcs_uri, "p1", "video")
    mask = await inpaint_route.get_signed_upload_url(signed_request(name="mask.png", file_type="mask"), OWNER)
    assert vja.gcs_upload_ok(mask.gcs_uri, "p1", "mask")


@pytest.mark.asyncio
async def test_an_upload_refusal_is_logged_with_the_user_never_a_name(world, caplog):
    with caplog.at_level(logging.WARNING, logger=inpaint_route.logger.name):
        await refused(inpaint_route.get_signed_upload_url(signed_request(name="../secret"), OWNER))
    assert [r.getMessage() for r in caplog.records] == [
        "[VIDEO-INPAINT-API] upload refused (no access to the project or a bad name) user=u1"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("user,project_id,name", [
    (OTHER, "p1", "clip.mp4"), (FORGED, "p1", "clip.mp4"), (OWNER, "p2", "clip.mp4"), (OWNER, "missing", "clip.mp4"),
    (OWNER, "p1", "../../p2/video/x.mp4"), (OWNER, "p1", "a/b.mp4"), (OWNER, "p1", ".."), (OWNER, "p1", ""),
])
async def test_an_upload_url_is_refused_outside_the_user_s_projects_or_for_a_bad_name(world, user, project_id, name):
    detail = await refused(inpaint_route.get_signed_upload_url(signed_request(project_id, name), user))
    assert detail == {"code": "forbidden", "message": "Only the project's owner or an admin can upload here"}
    assert world.signed == []


# --- the workers check again before their first read ---------------------------------------------------------------


class Stop(Exception):
    """Stops a worker at its first read once the test has seen it."""


def worker_world(monkeypatch, module, job, state, jobs=None):
    jobs = dict(jobs or {})

    async def get_job(job_id):
        return job if job_id == job.id else jobs.get(job_id)

    async def update_job(job_id, **fields):
        state.updates.append(fields)

    async def update_job_status(job_id, status, **fields):
        state.statuses.append((status, fields))

    async def move_to_dlq(*args):
        state.dlq.append(args)

    svc = SimpleNamespace(get_job=get_job, update_job=update_job, update_job_status=update_job_status,
                          mark_cancellation_requested=None, move_to_dlq=move_to_dlq)
    monkeypatch.setattr(module, "get_job_queue_service", lambda: svc)


def final_refusal(state):
    status, fields = state.statuses[-1]
    assert status == JobStatus.FAILED
    assert fields["error_message"] == REFUSED
    assert fields["error_code"] == "invalid_request" and fields["error_retryable"] is False


def new_state():
    return SimpleNamespace(updates=[], statuses=[], downloads=[], dlq=[], retries=[], provider=[])


def assemble_job(**fields):
    base = dict(id="ja", user_id="u1", project_id="p1", restyle_job_ids=["r1"], audio_url=AUDIO, audio_mode="original",
                cancellation_requested=False)
    base.update(fields)
    return SimpleNamespace(**base)


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"restyle_job_ids": ["rp2"]},
    {"restyle_job_ids": ["r1", "rp3"]},
    {"restyle_job_ids": ["rimg"]},
    {"restyle_job_ids": ["a/b"]},
    {"restyle_job_ids": ["r1"] * 201},
    {"audio_url": "https://evil.example/a.m4a"},
    {"audio_url": f"https://{CDN}/video-splitter/p2/s/audio.m4a"},
    {"user_id": "u2"},
    {"user_id": None},
    {"user_id": None, "project_id": "px", "restyle_job_ids": ["rpx"], "audio_url": None},  # a job with no user is nobody's
    {"project_id": "legacy"},
])
async def test_the_assemble_worker_reads_nothing_for_a_job_its_user_may_not_read(world, monkeypatch, fields):
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(**fields), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    result = await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert result["status"] == "failed" and state.downloads == []
    final_refusal(state)


@pytest.mark.asyncio
async def test_the_assemble_worker_refuses_without_a_cdn_host_before_any_read(world, monkeypatch):
    """P4d-R1-L1: an assemble job with no audio passes the route's checks; its worker must not build a segment address
    on a placeholder host when no CDN host is configured."""
    monkeypatch.setattr(get_settings(), "cloudfront_domain", "")
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(audio_url=None), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    result = await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert result["status"] == "failed" and state.downloads == []
    final_refusal(state)


@pytest.mark.asyncio
async def test_the_assemble_worker_takes_200_restyle_jobs(world, monkeypatch):
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(restyle_job_ids=["r1"] * 200), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)
        raise Stop("stop at the first read")

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert state.downloads == [f"https://{CDN}/seedance_1_mine.mp4"]


@pytest.mark.asyncio
async def test_a_restyle_job_s_own_file_is_read_not_its_stored_url(world, monkeypatch, caplog):
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)
        raise Stop("stop at the first read")

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    with caplog.at_level(logging.INFO, logger=assemble_worker.logger.name):
        await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert state.downloads == [f"https://{CDN}/seedance_1_mine.mp4"]
    assert "[VIDEO-ASSEMBLE-HANDLER] ja: downloading segment 0" in [r.getMessage() for r in caplog.records]
    assert not any(CDN in r.getMessage() or "elsewhere" in r.getMessage() for r in caplog.records)
    # Any other failure keeps its own classification: only a refusal is final.
    status, fields = state.statuses[-1]
    expected = assemble_worker.classify_exception(Stop("stop at the first read"))
    assert status == JobStatus.FAILED and fields["error_code"] == expected.code.value != "invalid_request"
    assert fields["error_retryable"] is expected.retryable


@pytest.mark.asyncio
async def test_the_assemble_worker_without_audio_reads_only_the_segments(world, monkeypatch):
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(audio_url=None), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)
        open(path, "wb").close()

    async def ffmpeg(args, label):
        open(args[-1], "wb").close()

    async def upload(data, key, content_type):
        state.provider.append(key)
        return f"https://{CDN}/{key}"

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    monkeypatch.setattr(assemble_worker, "_run_ffmpeg", ffmpeg)
    monkeypatch.setattr(assemble_worker, "upload_video", upload)
    result = await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert result["status"] == "completed"
    assert state.downloads == [f"https://{CDN}/seedance_1_mine.mp4"] and state.provider == ["projects/p1/assembled/ja.mp4"]


@pytest.mark.asyncio
async def test_the_assemble_worker_reads_the_audio_from_the_address_it_builds(world, monkeypatch, caplog):
    state = new_state()
    worker_world(monkeypatch, assemble_worker, assemble_job(audio_url=AUDIO.replace(CDN, CDN.upper())), state, RESTYLE)

    async def download(url, path):
        state.downloads.append(url)
        if "audio" in url:
            raise Stop("stop at the audio")
        open(path, "wb").close()

    async def ffmpeg(args, label):
        open(args[-1], "wb").close()

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    monkeypatch.setattr(assemble_worker, "_run_ffmpeg", ffmpeg)
    with caplog.at_level(logging.INFO, logger=assemble_worker.logger.name):
        await assemble_worker.process_video_assemble_generation("ja", "w1")
    assert state.downloads == [f"https://{CDN}/seedance_1_mine.mp4", AUDIO]
    assert "[VIDEO-ASSEMBLE-HANDLER] ja: downloading original audio" in [r.getMessage() for r in caplog.records]
    assert not any(CDN in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_restyle_job_moved_to_another_project_while_waiting_is_refused(world, monkeypatch):
    state = new_state()
    moved = restyle("rm", "p2")
    worker_world(monkeypatch, assemble_worker, assemble_job(restyle_job_ids=["rm"]), state, {"rm": moved})

    async def download(url, path):
        state.downloads.append(url)

    monkeypatch.setattr(assemble_worker, "_download_file", download)
    assert (await assemble_worker.process_video_assemble_generation("ja", "w1"))["status"] == "failed"
    assert state.downloads == []
    final_refusal(state)


def splitter_job(**fields):
    base = dict(id="js", user_id="u1", project_id="p1", source_video_url=SOURCE, status=JobStatus.PENDING,
                audio_mode="original", cancellation_requested=False, max_retries=3, retry_count=0)
    base.update(fields)
    return SimpleNamespace(**base)


def fake_http(state):
    class Client:
        def __init__(self, *args, **kwargs):
            state.provider.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, *args, **kwargs):
            state.downloads.append(url)
            raise Stop("stop at the first read")

    return SimpleNamespace(AsyncClient=Client)


@pytest.mark.asyncio
@pytest.mark.parametrize("fields,arg", [
    ({"source_video_url": "https://evil.example/x.mp4"}, "https://evil.example/x.mp4"),
    ({"source_video_url": f"https://{CDN}/projects/p2/x.mp4"}, f"https://{CDN}/projects/p2/x.mp4"),
    ({}, "https://evil.example/x.mp4"),  # the task's argument is not the stored source
    ({"source_video_url": None}, SOURCE),
    ({"user_id": "u2"}, SOURCE),
    ({"user_id": None}, SOURCE),
    ({"user_id": None, "project_id": "px", "source_video_url": f"https://{CDN}/projects/px/a.mp4"},
     f"https://{CDN}/projects/px/a.mp4"),
])
async def test_the_splitter_worker_reads_nothing_for_a_job_its_user_may_not_read(world, monkeypatch, fields, arg):
    state = new_state()
    worker_world(monkeypatch, splitter_worker, splitter_job(**fields), state)
    monkeypatch.setattr(splitter_worker, "httpx", fake_http(state))
    import app.workers.tasks as tasks

    async def retry(*args):
        state.retries.append(args)

    monkeypatch.setattr(tasks.retry_failed_video_splitter_job, "kiq", retry)
    result = await splitter_worker.process_video_splitter_generation("js", arg, None, "w1")
    assert result["status"] == "failed" and state.downloads == [] and state.retries == []
    final_refusal(state)


@pytest.mark.asyncio
async def test_the_splitter_worker_fetches_the_address_built_from_the_stored_key(world, monkeypatch, caplog):
    state = new_state()
    stored = SOURCE.replace(CDN, CDN.upper())
    worker_world(monkeypatch, splitter_worker, splitter_job(source_video_url=stored), state)
    monkeypatch.setattr(splitter_worker, "httpx", fake_http(state))
    import app.workers.tasks as tasks

    async def retry(*args):
        state.retries.append(args)

    monkeypatch.setattr(tasks.retry_failed_video_splitter_job, "kiq", retry)
    with caplog.at_level(logging.INFO, logger=splitter_worker.logger.name):
        await splitter_worker.process_video_splitter_generation("js", stored, None, "w1")
    assert state.downloads == [SOURCE]
    assert "[VIDEO-SPLITTER-HANDLER] js - Downloading the source video" in [r.getMessage() for r in caplog.records]
    assert not any(CDN in r.getMessage() for r in caplog.records)


def inpaint_job(**fields):
    base = dict(id="ji", user_id="u1", project_id="p1", video_gcs_uri=GS_VIDEO, s3_video_url=None, mask_gcs_uri=GS_MASK,
                status=JobStatus.PENDING, cancellation_requested=False, max_retries=1, retry_count=0, prompt="a hat",
                aspect_ratio="16:9", negative_prompt=None)
    base.update(fields)
    return SimpleNamespace(**base)


def inpaint_world(monkeypatch, state, job):
    worker_world(monkeypatch, inpaint_worker, job, state)
    settings = inpaint_worker.settings
    monkeypatch.setattr(settings, "vertex_ai_project_id", "vp")
    monkeypatch.setattr(settings, "gcs_output_bucket", "out")

    async def download(url):
        state.downloads.append(url)
        raise Stop("stop at the first read")

    async def submit(**kwargs):
        state.provider.append(kwargs)
        raise Stop("stop at the provider")

    monkeypatch.setattr(inpaint_worker.vertex_inpaint, "download_video_from_url", download)
    monkeypatch.setattr(inpaint_worker.vertex_inpaint, "submit_inpaint_job", submit)
    import app.workers.tasks as tasks

    async def retry(*args):
        state.retries.append(args)

    monkeypatch.setattr(tasks.retry_failed_video_inpaint_job, "kiq", retry)


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"video_gcs_uri": f"gs://{BUCKET}/video-inpaint/p2/video/{UUID}_clip.mp4"},
    {"video_gcs_uri": "gs://someone-elses-bucket/secret.mp4"},
    {"mask_gcs_uri": "gs://someone-elses-bucket/m.png"},
    {"mask_gcs_uri": GS_VIDEO},
    {"video_gcs_uri": None, "s3_video_url": "https://evil.example/x.mp4"},
    {"video_gcs_uri": None, "s3_video_url": f"https://{CDN}/seedance_2_theirs.mp4"},
    {"user_id": "u2"},
    {"user_id": None},
    {"user_id": None, "project_id": "px", "video_gcs_uri": GS_VIDEO.replace("/p1/", "/px/"),
     "mask_gcs_uri": GS_MASK.replace("/p1/", "/px/")},
])
async def test_the_inpaint_worker_reads_and_submits_nothing_for_a_job_its_user_may_not_read(world, monkeypatch, fields):
    state = new_state()
    inpaint_world(monkeypatch, state, inpaint_job(**fields))
    result = await inpaint_worker.process_video_inpaint_generation("ji", "w1")
    assert result["status"] == "failed" and state.downloads == [] and state.provider == [] and state.retries == []
    final_refusal(state)


@pytest.mark.asyncio
async def test_the_inpaint_worker_fetches_the_address_built_from_the_clip_s_key(world, monkeypatch):
    state = new_state()
    inpaint_world(monkeypatch, state, inpaint_job(video_gcs_uri=None, s3_video_url=CLIP.replace(CDN, CDN.upper())))
    await inpaint_worker.process_video_inpaint_generation("ji", "w1")
    assert state.downloads == [CLIP] and state.provider == []


@pytest.mark.asyncio
async def test_the_inpaint_worker_submits_the_project_s_own_uploads(world, monkeypatch):
    state = new_state()
    inpaint_world(monkeypatch, state, inpaint_job())
    await inpaint_worker.process_video_inpaint_generation("ji", "w1")
    assert state.downloads == []
    assert [(p["video_gcs_uri"], p["mask_gcs_uri"]) for p in state.provider] == [(GS_VIDEO, GS_MASK)]


# --- status and cancel: only the job's submitter (Phase 0 close-out; pre-existing checks, untested until now) --------


def _stored(job_id, user_id="u1"):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=job_id, user_id=user_id, project_id="p1", status=JobStatus.GENERATING, progress=10, error_code=None,
        error_message=None, error_retryable=None, created_at=now, updated_at=now, completed_at=None,
        assembled_video_url=None, restyle_job_ids=["r1"], video_url=None, audio_url=None, shot_manifest=None,
        s3_file_name=None,
    )


@pytest.fixture
def submitted(monkeypatch):
    state = SimpleNamespace(marked=[])

    async def get_job(job_id):
        return _stored(job_id) if job_id == "j-mine" else None

    async def mark_cancellation_requested(job_id):
        state.marked.append(job_id)
        return True

    service = SimpleNamespace(get_job=get_job, mark_cancellation_requested=mark_cancellation_requested)
    for module in (assemble_route, splitter_route, inpaint_route):
        monkeypatch.setattr(module, "get_job_queue_service", lambda: service)
    return state


ROUTES = [(assemble_route.get_assemble_job_status, assemble_route.cancel_assemble_job),
          (inpaint_route.get_inpaint_job_status, inpaint_route.cancel_inpaint_job),
          (splitter_route.get_video_splitter_job_status, splitter_route.cancel_video_splitter_job)]


@pytest.mark.asyncio
@pytest.mark.parametrize("read_status, cancel", ROUTES)
async def test_only_the_submitter_reads_or_cancels_a_video_job(submitted, read_status, cancel):
    for call in (read_status, cancel):
        for stranger in (OTHER, FORGED, ADMIN):  # no admin rule here: the submitter only
            detail = await refused(call("j-mine", stranger))
            assert "access" in str(detail)
    assert submitted.marked == []
    assert await read_status("j-mine", OWNER) is not None  # the submitter is answered
    assert (await cancel("j-mine", OWNER))["message"] == "Cancellation requested"
    assert submitted.marked == ["j-mine"]


@pytest.mark.asyncio
async def test_an_inpaint_with_no_video_is_a_422_and_nothing_created(world):
    """Close-out (route mutant RM124): neither a GCS upload nor an S3 video is refused before anything else."""
    from app.models.job import VideoInpaintSubmitRequest

    request = VideoInpaintSubmitRequest(project_id="p1", mask_gcs_uri=f"gs://{BUCKET}/p1/mask/m.png",
                                                      prompt="remove the cup")
    await refused(inpaint_route.submit_inpaint_job(request, OWNER), 422)
    assert world.created == [] and world.queued == [] and world.reads == []


def test_a_restyle_job_with_no_project_is_never_one_of_an_empty_project():
    """Close-out (tool survivor L154 of ``video_job_access.py``): a job document with no ``project_id`` matches no
    project, not even an empty project ID."""
    job = SimpleNamespace(type=JobType.VIDEO_RESTYLE, s3_file_name="seedance_1_mine.mp4")
    for project_id in ("", "p1"):
        with pytest.raises(vja.VideoJobRefused):
            vja.check_restyle_job(job, project_id)

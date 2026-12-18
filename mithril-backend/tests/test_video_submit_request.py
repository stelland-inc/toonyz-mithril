"""#1165: the provider request the video handler builds, per kind of job."""

from datetime import UTC, datetime

from app.models.job import JobDocument, JobStatus
from app.workers.handlers.video_generation import _build_video_request


def _job(**fields) -> JobDocument:
    base = dict(
        id="j", project_id="p", scene_index=0, clip_index=0, provider_id="seedance", prompt="x",
        image_url="s", video_reference_image_urls=["r1", "r2"], duration=5, aspect_ratio="16:9",
        status=JobStatus.PENDING, user_id="u", created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
    )
    return JobDocument(**{**base, **fields})


def test_plain_job_is_silent():
    request = _build_video_request(_job(), "x")
    assert request.generate_audio is False
    assert request.reference_video_url is None


def test_sound_job_carries_audio_and_ordered_images():
    request = _build_video_request(_job(generate_audio=True), "x")
    assert request.generate_audio is True
    assert request.image_url == "s" and request.reference_image_urls == ["r1", "r2"]


def test_restyle_job_keeps_its_fields_and_value():
    restyle = dict(reference_video_url="v", reference_audio_url="a", model_override="m")
    on = _build_video_request(_job(generate_audio=True, **restyle), "x")
    off = _build_video_request(_job(generate_audio=None, **restyle), "x")
    assert on.generate_audio is True and off.generate_audio is False
    assert on.reference_video_url == "v" and on.reference_audio_url == "a" and on.model_override == "m"

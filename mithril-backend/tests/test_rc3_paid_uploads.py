"""A paid RC3 picture or clip is not lost to one failed upload (Guardians ep.1, 2026-12-17: a paid view was). The upload
is free, so it is tried again; the provider is never asked twice. Offline and $0."""

from __future__ import annotations

import pytest

from app.workers import completion_guard
from app.workers.handlers import rc3_clip_generation as clips
from app.workers.handlers import rc3_frame_generation as handler
from tests.test_rc3_frame_handler import env  # noqa: F401  (a fixture)


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    async def sleep(_seconds):
        return None

    monkeypatch.setattr(completion_guard, "_sleep", sleep)


def flaky(failures, calls):
    async def upload(body, key, *_rest):
        calls.append((body, key))
        if len(calls) <= failures:
            raise OSError("connection reset")
        return f"https://cdn/{key}"

    return upload


@pytest.mark.asyncio
@pytest.mark.parametrize("failures, status, tries", [(1, "completed", 2), (2, "completed", 3), (9, "failed", 3)])
async def test_a_drawn_keyframe_survives_a_short_upload_failure_for_one_payment(env, monkeypatch, failures, status, tries):  # noqa: F811
    calls: list = []
    monkeypatch.setattr(handler, "upload_image", flaky(failures, calls))
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == status and len(calls) == tries
    assert len({c for c in calls}) == 1  # the same picture, the same key
    assert len(env.credits.rows) == 1 and len(env.provider.requests) == 1  # one draw, paid once


@pytest.mark.asyncio
async def test_a_long_upload_outage_never_draws_the_picture_again(env, monkeypatch):  # noqa: F811
    """With the durable runtime on, a lost connection used to send the whole job round again, the paid draw included."""
    from app.runtime import lease

    scheduled = []

    async def schedule_retry(job_id, attempt, reason):
        scheduled.append(job_id)
        return True

    monkeypatch.setattr(lease, "schedule_retry", schedule_retry)
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(handler, "upload_image", flaky(9, []))
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and "was drawn but could not be stored" in result["error"]
    assert scheduled == [] and len(env.provider.requests) == 1


@pytest.mark.asyncio
async def test_a_rendered_clip_is_uploaded_again_and_the_last_failure_is_raised(monkeypatch):
    calls: list = []
    monkeypatch.setattr(clips, "upload_video", flaky(2, calls))
    assert await clips._keep_video("job-1", b"mp4", "k.mp4") == "https://cdn/k.mp4" and len(calls) == 3
    monkeypatch.setattr(clips, "upload_video", flaky(9, []))
    with pytest.raises(OSError):
        await clips._keep_video("job-1", b"mp4", "k.mp4")


def test_every_paid_rc3_upload_goes_through_the_bounded_retry():
    """A bare upload in these files would lose a paid result again."""
    import inspect
    import re

    from app.api.routes import rc3_voice_bible, rc3_world
    from app.services import rc3_background_views, rc3_bible_views
    from app.workers.handlers import rc3_lipsync

    for module in (clips, handler, rc3_world, rc3_background_views, rc3_bible_views, rc3_voice_bible, rc3_lipsync):
        source = inspect.getsource(module)
        assert not re.search(r"await upload_(image|video)\(", source), module.__name__
        assert re.search(r"upload_with_retry\(", source), module.__name__

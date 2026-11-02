"""#978 FR5: the video submit carries the clip's character reference format and ID only keeps
a subject where the `{ID}` placeholder stood alone."""

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.errors import VideoJobError
from app.models.job import CharacterRefFormat, JobDocument, JobStatus, JobSubmitRequest, JobType
from app.services.firestore import JobQueueService
from app.workers.handlers import video_generation as handler

START = "https://cdn/start.webp"
SHEET_A = "https://cdn/a.webp"


def _request(**overrides) -> JobSubmitRequest:
    base = {
        "project_id": "p", "scene_index": 0, "clip_index": 0, "provider_id": "seedance",
        "prompt": "x", "duration": 5, "aspect_ratio": "16:9",
    }
    return JobSubmitRequest(**(base | overrides))


# --- request model: allowlist, unknown is Default ----------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ("id_only", CharacterRefFormat.ID_ONLY),
        ("id_appearance", CharacterRefFormat.ID_APPEARANCE),
        (None, None),
        ("ID_ONLY", None),
        ("bogus", None),
        (7, None),
    ],
)
def test_request_format_is_an_allowlist(value, expected):
    assert _request(character_ref_format=value).character_ref_format == expected


def test_request_without_the_field_is_default():
    assert _request().character_ref_format is None


def test_create_job_copies_the_format_onto_the_job_doc():
    ref = MagicMock()
    ref.set = AsyncMock()
    service = JobQueueService.__new__(JobQueueService)
    service._job_ref = lambda job_id: ref
    job = _create(service, _request(character_ref_format="id_only"))
    assert job.character_ref_format == CharacterRefFormat.ID_ONLY
    assert ref.set.call_args.args[0]["character_ref_format"] == "id_only"
    assert _create(service, _request()).character_ref_format is None


def _create(service, request) -> JobDocument:
    import asyncio

    return asyncio.run(service.create_job(request, "user-1"))


# --- handler: the noun is passed only for ID only -----------------------------------------------


def _job(**kw) -> JobDocument:
    now = datetime.now(timezone.utc)
    defaults = dict(
        id=str(uuid.uuid4()), type=JobType.VIDEO, project_id="p", scene_index=0, clip_index=0,
        provider_id="seedance", prompt="[0s] {C_A} opens the door.", aspect_ratio="16:9",
        status=JobStatus.PENDING, created_at=now, updated_at=now, user_id="u",
        image_url=START, video_reference_image_urls=[SHEET_A], video_reference_ids=["C_A"], duration=5,
    )
    return JobDocument(**(defaults | kw))


async def _resolved_prompt(monkeypatch, job: JobDocument) -> str | None:
    svc = MagicMock()
    svc.update_job = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(handler, "_try_attach_revoice_audio", AsyncMock(return_value=False))
    monkeypatch.setattr(handler.settings, "seedance_reference_binding_enabled", True)
    provider = SimpleNamespace(id="seedance", validate_request=lambda request: "stop here")
    with pytest.raises(VideoJobError):
        await handler._stage_submit(job, provider, "key", MagicMock())
    calls = [c.kwargs for c in svc.update_job.call_args_list if "resolved_prompt" in c.kwargs]
    return calls[0]["resolved_prompt"] if calls else None


@pytest.mark.anyio
async def test_id_only_names_the_subject(monkeypatch):
    out = await _resolved_prompt(monkeypatch, _job(character_ref_format=CharacterRefFormat.ID_ONLY))
    assert out.endswith("[0s] the character from Image 2 opens the door.")


@pytest.mark.anyio
@pytest.mark.parametrize("fmt", [None, CharacterRefFormat.ID_APPEARANCE])
async def test_other_formats_keep_todays_binding(monkeypatch, fmt):
    out = await _resolved_prompt(monkeypatch, _job(character_ref_format=fmt))
    assert out.endswith("[0s] from Image 2 opens the door.")

"""#1071: a sheet redraw that edits the current picture, from job creation to the model request."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.core.errors import ErrorCode, VideoJobError
from app.core.style_scorer import StyleScore
from app.models.job import JobDocument, JobStatus, JobType, PropDesignSheetJobSubmitRequest
from app.prompts.rc3_sheet_edit import ACTIVE_RC3_SHEET_EDIT_PROMPT
from app.services.firestore import JobQueueService
from app.workers.handlers import prop_design_sheet_generation as handler

BASE_URL = "https://cdn/sheets/mina.png"
EDIT = {"edit_base_url": BASE_URL, "edit_before": "a black coat", "edit_after": "a white hanbok", "style_text": "cartoon"}


def make_job(**overrides) -> JobDocument:
    base = dict(
        id="job1", type=JobType.PROP_DESIGN_SHEET, project_id="p", scene_index=0, clip_index=0, provider_id="gemini",
        prompt="SHEET PROMPT", aspect_ratio="16:9", status=JobStatus.PENDING, user_id="u", prop_id="prop1",
        prop_category="character", created_at="2026-11-30T00:00:00+00:00", updated_at="2026-11-30T00:00:00+00:00",
    )
    return JobDocument(**{**base, **overrides})


# --- the switch and job creation (S1, B1-B3) ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_config_says_sheet_edit_redraw_is_on():
    """Always on since intent/1080-rc3-switches-are-too-many-to-set; still sent so an older page reads the same value."""
    from app.api.routes import rc3_approvals

    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    assert config["sheetEditRedraw"] is True


async def create(request_fields: dict) -> JobDocument:
    service = JobQueueService.__new__(JobQueueService)
    ref = MagicMock()
    ref.set = AsyncMock()
    service._job_ref = lambda _job_id: ref
    request = PropDesignSheetJobSubmitRequest(
        project_id="p", prop_id="prop1", prop_name="Mina", category="character", prompt="SHEET PROMPT",
        **request_fields,
    )
    job = await service.create_prop_design_sheet_job(request, "u")
    assert ref.set.await_args.args[0] == job.model_dump(mode="json")
    return job


@pytest.mark.asyncio
async def test_the_edit_fields_are_stored(monkeypatch):
    job = await create(EDIT)
    assert {name: getattr(job, name) for name in EDIT} == EDIT
    assert job.prompt == "SHEET PROMPT"


@pytest.mark.parametrize("missing", ["edit_base_url", "edit_before", "edit_after"])
def test_an_edit_needs_the_picture_and_both_texts(missing):
    fields = {**{k: v for k, v in EDIT.items() if k != "style_text"}, missing: "  "}
    with pytest.raises(ValidationError, match="all three or none"):
        PropDesignSheetJobSubmitRequest(
            project_id="p", prop_id="prop1", prop_name="Mina", category="character", prompt="SHEET PROMPT", **fields
        )
    # None of them (a fresh draw, with or without the style text) is fine.
    PropDesignSheetJobSubmitRequest(
        project_id="p", prop_id="prop1", prop_name="Mina", category="character", prompt="P", style_text="cartoon"
    )


def test_a_job_doc_from_before_the_fields_still_loads():
    old = make_job().model_dump(mode="json")
    for name in (*EDIT, "edit_correction"):
        del old[name]
    job = JobDocument(**old)
    assert job.edit_base_url is None and job.edit_correction is None


# --- the worker (B4, B6, B8) ----------------------------------------------------------------------------------------


@pytest.fixture
def worker(monkeypatch):
    """The handler with its queue, downloads and model faked; ``requests`` is what reached the model."""
    queue = MagicMock()
    queue.update_job = AsyncMock()
    queue.update_job_status = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)

    async def download(url):
        if url == "https://cdn/gone.png":
            raise RuntimeError("404")
        return url.encode()

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(handler, "make_blank_page", lambda _ratio: b"LAYOUT")
    requests = []

    async def generate(request, _api_key):
        requests.append(request)
        return b"png"

    monkeypatch.setattr(handler.gemini_image_provider, "generate_image", generate)
    return SimpleNamespace(queue=queue, requests=requests)


async def prepare_and_generate(worker, job: JobDocument):
    anchors, identity, references, negatives, base = await handler._stage_prepare(job, MagicMock())
    await handler._generate_with_gemini(job, anchors, identity, references, negatives, "key", edit_base=base)
    return worker.requests[-1]


REFS = {
    "reference_urls": ["https://cdn/style.png", "https://cdn/base-face.png", "https://cdn/upload.png"],
    "style_anchors_used": ["https://cdn/style.png"],
    "identity_anchors_used": ["https://cdn/base-face.png"],
}


@pytest.mark.asyncio
@pytest.mark.parametrize(("category", "kind"), [("character", "character"), ("object", "item")])
async def test_an_edit_sends_the_picture_as_the_edit_source_only(worker, category, kind):
    job = make_job(prop_category=category, **REFS, **EDIT)
    request = await prepare_and_generate(worker, job)
    base = BASE_URL.encode()
    assert request.edit_image == base
    assert base not in request.anchor_images + request.identity_anchor_images + request.reference_images
    assert request.layout_page_image is None
    assert request.prompt == ACTIVE_RC3_SHEET_EDIT_PROMPT.render(
        kind=kind, before="a black coat", after="a white hanbok", style="cartoon"
    )
    assert request.prompt_version == ACTIVE_RC3_SHEET_EDIT_PROMPT.version
    assert request.style_prompt is None
    # The other pictures go as on any draw.
    assert request.anchor_images == [b"https://cdn/style.png"]
    assert request.identity_anchor_images == [b"https://cdn/base-face.png"]
    assert request.reference_images == [b"https://cdn/upload.png"]
    assert job.prompt == "SHEET PROMPT"


@pytest.mark.asyncio
async def test_a_job_without_an_edit_base_is_sent_as_before(worker):
    request = await prepare_and_generate(worker, make_job(style_text="cartoon", **REFS))
    assert request.prompt == "SHEET PROMPT"
    assert request.prompt_version is None
    assert request.edit_image is None
    assert request.layout_page_image == b"LAYOUT"


@pytest.mark.asyncio
async def test_a_base_that_cannot_be_read_fails_the_job(worker):
    job = make_job(**{**EDIT, "edit_base_url": "https://cdn/gone.png"})
    with pytest.raises(VideoJobError) as raised:
        await handler._stage_prepare(job, MagicMock())
    assert raised.value.code == ErrorCode.INVALID_REQUEST
    assert raised.value.message == "edit base could not be read"
    assert worker.requests == []


@pytest.mark.asyncio
async def test_the_wavespeed_path_refuses_an_edit():
    with pytest.raises(VideoJobError) as raised:
        await handler._generate_with_wavespeed(make_job(**EDIT))
    assert raised.value.code == ErrorCode.INVALID_REQUEST


# --- the style retry (B5) -------------------------------------------------------------------------------------------


async def retry(monkeypatch, worker, job: JobDocument) -> JobDocument:
    """One failed score on ``job``; returns the job as the retry task would load it."""
    from app.workers import tasks

    monkeypatch.setattr(tasks.retry_style_prop_design_sheet_job, "kiq", AsyncMock())
    score = StyleScore(score=0.2, pass_=False, reason="", drift_description="it turned photographic")
    corrective = handler._build_corrective_prompt(job.prompt, score.drift_description)
    await handler._queue_style_retry(job, corrective, score, "key")
    updates = {k: v for k, v in worker.queue.update_job.await_args.kwargs.items() if k != "status"}
    return job.model_copy(update=updates)


@pytest.mark.asyncio
async def test_a_style_retry_of_an_edit_corrects_the_instruction_not_the_prompt(monkeypatch, worker):
    retried = await retry(monkeypatch, worker, make_job(**EDIT))
    assert retried.prompt == "SHEET PROMPT"
    assert {name: getattr(retried, name) for name in EDIT} == EDIT
    assert retried.style_retry_count == 1
    request = await prepare_and_generate(worker, retried)
    assert request.edit_image == BASE_URL.encode()
    assert "The previous attempt drifted: it turned photographic." in request.prompt


@pytest.mark.asyncio
async def test_a_style_retry_of_a_fresh_draw_is_unchanged(monkeypatch, worker):
    retried = await retry(monkeypatch, worker, make_job())
    assert retried.prompt == handler._build_corrective_prompt("SHEET PROMPT", "it turned photographic")
    assert retried.edit_correction is None


# --- sheets from comic panels (#1209) -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_from_panels_is_stored_and_off_by_default():
    assert (await create({"from_panels": True})).from_panels is True
    assert (await create({})).from_panels is False


@pytest.mark.asyncio
async def test_a_panel_that_cannot_be_read_fails_the_job(worker):
    refs = {"reference_urls": ["https://cdn/gone.png"], "identity_anchors_used": ["https://cdn/gone.png"]}
    with pytest.raises(VideoJobError) as raised:
        await handler._stage_prepare(make_job(from_panels=True, **refs), MagicMock())
    assert raised.value.code == ErrorCode.INVALID_REQUEST
    # Without the flag, a picture that cannot be read is left out, as before.
    _, identity, _, _, _ = await handler._stage_prepare(make_job(**refs), MagicMock())
    assert identity == []

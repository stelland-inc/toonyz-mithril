"""#987: `prompt_source` rides from the submit request to the job doc; old docs without it parse."""

from datetime import datetime, timezone

from app.models.job import JobDocument, JobSubmitRequest, PromptSource

_REQUEST = dict(
    project_id="p", scene_index=0, clip_index=0, provider_id="seedance", prompt="x",
    duration=5, aspect_ratio="16:9",
)

_NOW = datetime.now(timezone.utc)
_DOC = {**{k: v for k, v in _REQUEST.items() if k != "duration"}, "id": "1", "created_at": _NOW, "updated_at": _NOW, "user_id": "u"}


def test_request_without_prompt_source_is_none():
    assert JobSubmitRequest(**_REQUEST).prompt_source is None


def test_request_round_trips_into_the_job_doc():
    request = JobSubmitRequest(
        **_REQUEST,
        prompt_source={"kind": "direction_analysis", "format": "beat", "da_prompt_version": "v7", "da_job_id": "j"},
    )
    doc = JobDocument(**_DOC, prompt_source=request.prompt_source)
    assert doc.prompt_source == PromptSource(kind="direction_analysis", format="beat", da_prompt_version="v7", da_job_id="j")
    assert JobDocument(**doc.model_dump()).prompt_source == doc.prompt_source


def test_multi_shot_format_round_trips():
    request = JobSubmitRequest(
        **_REQUEST,
        prompt_source={"kind": "direction_analysis", "format": "multi_shot", "da_prompt_version": "v7", "da_job_id": "j"},
    )
    doc = JobDocument(**_DOC, prompt_source=request.prompt_source)
    assert doc.prompt_source.format == "multi_shot"
    assert JobDocument(**doc.model_dump()).prompt_source == doc.prompt_source


def test_old_job_doc_without_the_field_still_parses():
    assert JobDocument(**_DOC).prompt_source is None


def test_create_job_copies_prompt_source():
    import inspect

    from app.services.firestore import JobQueueService

    assert "prompt_source=request.prompt_source" in inspect.getsource(JobQueueService.create_job)

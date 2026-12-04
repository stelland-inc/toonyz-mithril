"""M1 U3 (security): who may start a conversion, and of what.

A conversion submitted for a project becomes that project's conversion: when it completes, the server writes it into the
project's ``idConverter`` record (``batchJobId``) and its chunks under the project's S3 files, and U3 binds the
project's script runs to it. So only the project's owner or an admin may start one (the page's own rule,
``hasProjectAccess``), and only from the project's own files.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
from app.api.routes import id_converter_jobs as routes
from app.models.job import IdConverterBatchJobSubmitRequest, IdConverterGlossaryJobSubmitRequest, JobStatus

PROJECTS = {"mine": {"ownerId": "u1"}, "theirs": {"ownerId": "u2"}, "legacy": {"ownerId": ""}, "bare": {}}
ADMINS = {"a1"}  # mithrilUsers/{uid}.role == "admin"
OWNER, OTHER, ADMIN = SimpleNamespace(uid="u1", role=None), SimpleNamespace(uid="u2", role="user"), SimpleNamespace(uid="a1", role="admin")


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(created=[], queued=[], reads=[], requests=[], queued_keys=[])

    async def get_project(project_id):
        state.reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    def job():
        return SimpleNamespace(id=f"j{len(state.created)}", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def create(req, uid):
        state.created.append((req.project_id, uid))
        state.requests.append(req)
        return job()

    async def queue(job_id, api_key):
        state.queued.append(job_id)
        state.queued_keys.append(api_key)

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    state.admin_reads = []
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits
    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(routes, "get_job_queue_service",
                        lambda: SimpleNamespace(create_id_converter_glossary_job=create, create_id_converter_batch_job=create))
    monkeypatch.setattr(routes.process_id_converter_glossary_job, "kiq", queue)
    monkeypatch.setattr(routes.process_id_converter_batch_job, "kiq", queue)
    return state


def batch(project_id, **sources):
    sources = sources or {"source_key": f"mithril/{project_id}/id-converter/source.txt"}
    return IdConverterBatchJobSubmitRequest(project_id=project_id, glossary=[], **sources)


def glossary(project_id, **sources):
    sources = sources or {"source_key": f"mithril/{project_id}/id-converter/source.txt"}
    return IdConverterGlossaryJobSubmitRequest(project_id=project_id, **sources)


async def submit(kind, request, user):
    route = routes.submit_batch_conversion_job if kind == "batch" else routes.submit_glossary_analysis_job
    return await route(request, user)


KINDS = [("batch", batch), ("glossary", glossary)]


# --- who may --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,make", KINDS)
async def test_the_owner_may_convert_their_project(world, kind, make):
    response = await submit(kind, make("mine"), OWNER)
    assert response.job_id == "j1" and world.created == [("mine", "u1")] and world.queued == ["j1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,make", KINDS)
async def test_an_admin_may_convert_any_existing_project(world, kind, make):
    for project_id in ("mine", "theirs", "legacy", "bare"):
        await submit(kind, make(project_id), ADMIN)
    assert [p for p, _ in world.created] == ["mine", "theirs", "legacy", "bare"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,make", KINDS)
@pytest.mark.parametrize("project_id,user", [
    ("theirs", OWNER),  # another user's project: the ID substituted in the request
    ("mine", OTHER),
    ("legacy", OWNER),  # no owner: the admins' only, as on the page
    ("bare", OWNER),
    ("missing", OWNER),  # no such project
    ("missing", ADMIN),
])
async def test_anyone_else_is_refused_and_nothing_is_created_or_queued(world, kind, make, project_id, user):
    with pytest.raises(HTTPException) as refused:
        await submit(kind, make(project_id), user)
    assert refused.value.status_code == 403 and refused.value.detail["code"] == "forbidden"
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_user_with_no_id_owns_no_project_without_an_owner(world):
    for project_id in ("legacy", "bare"):
        with pytest.raises(HTTPException):
            await submit("batch", batch(project_id), SimpleNamespace(uid="", role="user"))
    assert world.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["", "p/1", "p.1", "../mine", "mine/../theirs", "mine ", "a" * 129])
async def test_an_id_that_is_no_project_id_is_refused_without_a_read(world, project_id):
    request = IdConverterBatchJobSubmitRequest(project_id=project_id, glossary=[], chunks=[{"originalIndex": 0, "originalText": "x"}])
    with pytest.raises(HTTPException) as refused:
        await routes.submit_batch_conversion_job(request, ADMIN)
    assert refused.value.status_code == 403 and world.reads == [] and world.created == []


@pytest.mark.asyncio
async def test_an_admin_is_one_by_mithril_users_not_by_the_forwarded_role(world):
    """``require_admin``'s rule: the backend does not trust the proxy's role alone."""
    with pytest.raises(HTTPException) as refused:
        await submit("batch", batch("theirs"), SimpleNamespace(uid="u9", role="admin"))  # says admin, is not
    assert refused.value.status_code == 403 and world.admin_reads == ["u9"]
    await submit("batch", batch("theirs"), SimpleNamespace(uid="a1", role=None))  # is admin, says nothing (a token)
    assert world.created == [("theirs", "a1")]


@pytest.mark.asyncio
async def test_the_owner_is_never_asked_to_be_an_admin(world):
    await submit("batch", batch("mine"), OWNER)
    assert world.admin_reads == []


@pytest.mark.asyncio
async def test_a_user_role_given_by_anyone_but_admin_counts_for_nothing(world):
    for role in (None, "", "user", "Admin", "admin "):
        with pytest.raises(HTTPException):
            await submit("batch", batch("theirs"), SimpleNamespace(uid="u1", role=role))
    assert world.created == []


# --- of what ----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,make", KINDS)
@pytest.mark.parametrize("sources", [
    {"source_key": "mithril/mine/id-converter/source.txt"},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/f1.txt"},
                         {"id": "c2", "key": f"mithril/mine/id-converter/chapters/{'a' * 64}.txt"}]},
])
async def test_the_projects_own_story_files_are_accepted(world, kind, make, sources):
    await submit(kind, make("mine", **sources), OWNER)
    assert world.created == [("mine", "u1")]


@pytest.mark.asyncio
async def test_inline_sources_need_no_key(world):
    await submit("batch", batch("mine", chunks=[{"originalIndex": 0, "originalText": "x"}]), OWNER)
    await submit("glossary", glossary("mine", original_text="x"), OWNER)
    assert len(world.created) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,make", KINDS)
@pytest.mark.parametrize("sources", [
    {"source_key": "mithril/theirs/id-converter/source.txt"},  # another project's story
    {"source_key": "mithril/mine-2/id-converter/source.txt"},  # a project whose ID starts with this one's
    {"source_key": "mithril/mine"},
    {"source_key": "/mithril/mine/id-converter/source.txt"},
    {"source_key": "mithril/mine/../theirs/id-converter/source.txt"},
    {"source_key": "mithril/mine/./id-converter/source.txt"},
    {"source_key": "mithril/mine//id-converter/source.txt"},
    {"source_key": "mithril/mine/id-converter/source.txt\n"},
    {"source_key": "mithril/mine/id-converter/source\x1f.txt"},
    {"source_key": "mithril/mine/id-converter/source\x00.txt"},
    {"source_key": "rc3/mine/run-1/source.txt"},
    # only the story's files: not a prepared text, an image, or another job's output of the same project
    {"source_key": "mithril/mine/id-converter/file-1b2c/converted.txt"},
    {"source_key": "mithril/mine/id-converter/0b8e5c1e/chunk-0000.txt"},
    {"source_key": "mithril/mine/i2v/pages/1.webp"},
    {"source_key": "mithril/mine/id-converter/pending.txt"},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/a b.txt"}]},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/f1.json"}]},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/sub/f1.txt"}]},
    {"chapter_sources": [{"id": "c1", "key": f"mithril/mine/id-converter/chapters/{'a' * 65}.txt"}]},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/source.txt"}]},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine.x/id-converter/chapters/f1.txt"}]},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/f1.txt"},
                         {"id": "c2", "key": "mithril/theirs/id-converter/chapters/f2.txt"}]},
])
async def test_a_source_that_is_not_the_projects_own_is_refused(world, kind, make, sources):
    with pytest.raises(HTTPException) as refused:
        await submit(kind, make("mine", **sources), OWNER)
    assert refused.value.status_code == 422 and refused.value.detail["code"] == "invalid_source"
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_access_is_checked_before_the_sources(world):
    """Another user's project is refused as such, whatever its sources say."""
    with pytest.raises(HTTPException) as refused:
        await submit("batch", batch("theirs", source_key="mithril/elsewhere/x.txt"), OWNER)
    assert refused.value.status_code == 403


# --- never a file URI (SR-6) -----------------------------------------------------------------------------------------
# The glossary prompt reads a job's file URI instead of its text, and the source check above cannot check a URI. So the
# server drops it, logs the drop without the URI's value, and the job reads only the project's own story.

FILE_URI = "https://generativelanguage.googleapis.com/v1beta/files/not-this-projects-file"
OWN_SOURCES = [
    {"source_key": "mithril/mine/id-converter/source.txt"},
    {"chapter_sources": [{"id": "c1", "key": "mithril/mine/id-converter/chapters/f1.txt"}]},
    {"original_text": "x"},
]


def _drops(caplog) -> list:
    return [r for r in caplog.records if "file_uri dropped" in r.getMessage()]


@pytest.mark.asyncio
@pytest.mark.parametrize("sources", OWN_SOURCES)
@pytest.mark.parametrize("file_uri", [FILE_URI, "gs://bucket/other.txt", ""])
async def test_a_file_uri_is_dropped_and_the_job_keeps_its_own_story(world, caplog, sources, file_uri):
    with caplog.at_level(logging.DEBUG):
        response = await submit("glossary", glossary("mine", file_uri=file_uri, **sources), OWNER)
    assert response.job_id == "j1" and world.created == [("mine", "u1")] and world.queued == ["j1"]
    stored = world.requests[0]
    assert stored.file_uri is None
    assert stored.model_dump(exclude={"file_uri"}) == glossary("mine", **sources).model_dump(exclude={"file_uri"})
    drops = _drops(caplog)
    assert len(drops) == 1 and drops[0].levelno == logging.WARNING
    assert "user=u1" in drops[0].getMessage() and "project=mine" in drops[0].getMessage()
    if file_uri:
        assert file_uri not in caplog.text  # the value is never logged


@pytest.mark.asyncio
@pytest.mark.parametrize("sources", OWN_SOURCES)
async def test_the_drop_changes_nothing_but_the_uri(world, sources):
    """The custom API key and every other field reach the store and the queue as sent."""
    sent = glossary("mine", file_uri=FILE_URI, api_key="custom-key", **sources)
    await submit("glossary", sent, OWNER)
    stored = world.requests[0]
    assert stored.model_dump() == {**sent.model_dump(), "file_uri": None}
    assert stored.api_key == "custom-key" and world.queued_keys == ["custom-key"]


@pytest.mark.asyncio
@pytest.mark.parametrize("sources", OWN_SOURCES)
async def test_without_a_file_uri_nothing_is_dropped_or_logged(world, caplog, sources):
    request = glossary("mine", **sources)
    with caplog.at_level(logging.DEBUG):
        await submit("glossary", request, OWNER)
    assert world.requests == [request] and world.requests[0].file_uri is None
    assert _drops(caplog) == []


@pytest.mark.asyncio
async def test_a_file_uri_does_not_change_who_is_refused(world):
    with pytest.raises(HTTPException) as refused:
        await submit("glossary", glossary("theirs", source_key="mithril/theirs/id-converter/source.txt", file_uri=FILE_URI), OWNER)
    assert refused.value.status_code == 403
    with pytest.raises(HTTPException) as refused:
        await submit("glossary", glossary("mine", source_key="mithril/theirs/id-converter/source.txt", file_uri=FILE_URI), OWNER)
    assert refused.value.status_code == 422
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [FILE_URI, None])
async def test_the_worker_never_attaches_a_stored_file_uri(monkeypatch, caplog, stored):
    """A job stored before the route dropped it, or by any other writer, still reads only its own story text."""
    from tests.test_id_converter_character_registry import REPORT, Wiring
    from app.workers.handlers import id_converter_generation as handler

    wiring = Wiring(monkeypatch, gate=False, series_id=None, resolve=AsyncMock(return_value=({}, REPORT)))
    wiring.job.file_uri = stored
    with caplog.at_level(logging.DEBUG):
        result = await handler.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    call = handler._analyze_glossary_with_gemini.call_args
    assert call.args[0] == "text" and call.args[1] is None and "file_uri" not in call.kwargs
    ignored = [r for r in caplog.records if "stored file_uri ignored" in r.getMessage()]
    assert len(ignored) == (1 if stored else 0)
    if stored:
        assert ignored[0].levelno == logging.WARNING and "job1" in ignored[0].getMessage()
        assert FILE_URI not in caplog.text


def _failing_wiring(monkeypatch, stored, loaded_text):
    from tests.test_id_converter_character_registry import REPORT, Wiring
    from app.workers.handlers import id_converter_generation as handler

    wiring = Wiring(monkeypatch, gate=False, series_id=None, resolve=AsyncMock(return_value=({}, REPORT)))
    wiring.job.file_uri = stored
    wiring.job.max_retries, wiring.job.retry_count = 3, 0
    wiring.queue.move_to_dlq = AsyncMock()
    monkeypatch.setattr(handler, "_load_source_text", AsyncMock(return_value=loaded_text))
    return wiring, handler


@pytest.mark.asyncio
async def test_a_stored_uri_with_no_story_text_never_reaches_the_model(monkeypatch):
    """Without its URI such a job has no story (the loader returns ""); it fails for good, before any model call."""
    wiring, handler = _failing_wiring(monkeypatch, FILE_URI, "")
    result = await handler.process_glossary_analysis("job1")
    handler._analyze_glossary_with_gemini.assert_not_called()
    assert result["status"] == "failed" and result["error_code"] == "invalid_request"
    assert FILE_URI not in result["error_message"]
    wiring.converter.update_glossary.assert_not_called()
    failed = [c for c in wiring.queue.update_job_status.call_args_list if c.args[1] == JobStatus.FAILED]
    assert len(failed) == 1 and failed[0].kwargs["error_retryable"] is False


@pytest.mark.asyncio
async def test_a_stored_uri_with_no_story_text_records_its_fixed_reason(monkeypatch):
    """Phase gate GS-3: the job's recorded error is this fixed text, in the result, the job and the dead-letter entry."""
    wiring, handler = _failing_wiring(monkeypatch, FILE_URI, "")
    result = await handler.process_glossary_analysis("job1")
    reason = "This conversion has no story text of the project's own to read"
    assert result["error_message"] == reason
    failed = [c for c in wiring.queue.update_job_status.call_args_list if c.args[1] == JobStatus.FAILED]
    assert failed[0].kwargs["error_message"] == reason
    assert wiring.queue.move_to_dlq.call_args.args[1:3] == ("invalid_request", reason)


@pytest.mark.asyncio
async def test_without_a_stored_uri_an_empty_text_behaves_as_before(monkeypatch):
    """The refusal is the URI guard's only: a job with no URI and no text reaches the call as it did at base."""
    wiring, handler = _failing_wiring(monkeypatch, None, "")
    await handler.process_glossary_analysis("job1")
    call = handler._analyze_glossary_with_gemini.call_args
    assert call.args[0] == "" and call.args[1] is None

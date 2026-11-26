"""M1 U3 (security): who may start a conversion, and of what.

A conversion submitted for a project becomes that project's conversion: when it completes, the server writes it into the
project's ``idConverter`` record (``batchJobId``) and its chunks under the project's S3 files, and U3 binds the
project's script runs to it. So only the project's owner or an admin may start one (the page's own rule,
``hasProjectAccess``), and only from the project's own files.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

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
    state = SimpleNamespace(created=[], queued=[], reads=[])

    async def get_project(project_id):
        state.reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    def job():
        return SimpleNamespace(id=f"j{len(state.created)}", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def create(req, uid):
        state.created.append((req.project_id, uid))
        return job()

    async def queue(job_id, api_key):
        state.queued.append(job_id)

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

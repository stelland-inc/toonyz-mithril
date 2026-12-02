"""Phase 0 P0-4j (SR-31, SR-32): who may read the cross-user credit usage, and who may start a GPU evaluation.

SR-31: the six cross-user usage routes on the credits router are an admin's by ``mithrilUsers`` (``require_admin``),
never by the role the proxy forwards, checked before any read of the credit transactions. The routes that answer for
the caller's own usage are unchanged.

SR-32: the GPU-evaluation submit route checks the request's project (``require_project_access``'s rule: its owner, or
an admin by ``mithrilUsers``) and then that the source job is a stored job of that project, before it looks for an
earlier evaluation (the 409 answer), writes the job doc or lets the poller queue it. A missing, malformed or another
project's source job gets the same refusal as another user's project.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.api.rc3_access as access
from app.api import deps
from app.api.routes import credits as credits_routes
from app.api.routes import gpu_eval_jobs
from app.models.job import GpuEvalJobSubmitRequest, JobStatus
from app.services.firestore import DuplicateGpuEvalJob

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
FORGED = SimpleNamespace(uid="u9", role="admin", name=None, email=None)  # says admin, is not one
EMPTY = SimpleNamespace(uid="", role=None, name=None, email=None)
ADMINS = {"a1"}
PROJECTS = {
    "solo": {"ownerId": "u1"},
    "theirs": {"ownerId": "u2"},
    "ownerless": {},
    "odd-owner": {"ownerId": 7},
}
FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}
JOBS = {
    "j-own": SimpleNamespace(id="j-own", project_id="solo"),
    "j-own-dup": SimpleNamespace(id="j-own-dup", project_id="solo"),
    "j-theirs": SimpleNamespace(id="j-theirs", project_id="theirs"),
    "j-theirs-dup": SimpleNamespace(id="j-theirs-dup", project_id="theirs"),
    "j-ownerless": SimpleNamespace(id="j-ownerless", project_id="ownerless"),
    "j-no-project": SimpleNamespace(id="j-no-project", project_id=None),
    "j-odd-project": SimpleNamespace(id="j-odd-project", project_id=7),
}
# A source job that already has an evaluation for the evaluator: the 409 answer lists that evaluation's id and status.
EXISTING = {("j-own-dup", "noop"): [("e-own", "completed")], ("j-theirs-dup", "noop"): [("e-theirs", "completed")]}
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


@pytest.fixture
def store(monkeypatch):
    """Projects, ``mithrilUsers``, the job queue and the GPU-evaluation job write, each recorded."""
    state = SimpleNamespace(project_reads=[], admin_reads=[], calls=[])

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))

    async def get_job(job_id):
        state.calls.append(("get_job", job_id))
        return JOBS.get(job_id)

    async def create_gpu_eval_job(request, user_id):
        state.calls.append(("create_gpu_eval_job", request.project_id, request.source_job_id, user_id))
        existing = EXISTING.get((request.source_job_id, request.evaluator))
        if existing and not request.replace_existing:
            raise DuplicateGpuEvalJob(request.source_job_id, request.evaluator, existing)
        return SimpleNamespace(id="new-eval", status=JobStatus.PENDING, created_at=NOW)

    queue = SimpleNamespace(get_job=get_job, create_gpu_eval_job=create_gpu_eval_job)
    monkeypatch.setattr(gpu_eval_jobs, "get_job_queue_service", lambda: queue)
    return state


# ------------------------------------------------------------------------------------------------------------ SR-31

USAGE_CALLS = [
    "/credits/usage/summary",
    "/credits/usage/summary?user_id=u2&project_id=theirs",
    "/credits/usage/providers",
    "/credits/usage/stages?user_id=u2",
    "/credits/usage/projects",
    "/credits/usage/dashboard?project_id=theirs",
    "/credits/usage",
    "/credits/usage?user_id=u2&provider_id=gemini",
    "/credits/usage?limit=501",  # refused before the query is even validated
]
# The credit-service method each usage route reads through, with what it answers.
USAGE_READS = {
    "get_all_summary": {"total_used_usd": 0.0},
    "get_provider_breakdown": [],
    "get_stage_breakdown": [],
    "get_project_breakdown": [],
    "get_dashboard": {},
    "get_usage_breakdown": [],
    "get_user_summary": {"total_used_usd": 0.0},
    "get_project_usage": [],
}


@pytest.fixture
def credits_app(store, monkeypatch):
    def reader(name):
        async def read(*args, **kwargs):
            store.calls.append((name, args, kwargs))
            return USAGE_READS[name]

        return read

    service = SimpleNamespace(**{name: reader(name) for name in USAGE_READS})
    monkeypatch.setattr(credits_routes, "get_credits_service", lambda: service)
    application = FastAPI()
    application.include_router(credits_routes.router)
    caller = {}
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(**caller["user"])
    return SimpleNamespace(client=TestClient(application, raise_server_exceptions=False), caller=caller, state=store)


@pytest.mark.parametrize("path", USAGE_CALLS)
@pytest.mark.parametrize(
    "user", [{"uid": "u3", "role": "user"}, {"uid": "u9", "role": "admin"}, {"uid": ""}],
    ids=["user", "forged-admin-role", "no-uid"],
)
def test_a_cross_user_usage_route_refuses_a_non_admin(credits_app, path, user):
    credits_app.caller["user"] = user
    reply = credits_app.client.get(path)
    assert reply.status_code == 403
    assert reply.json() == {"detail": "Admin only"}
    assert credits_app.state.calls == []  # no read of anyone's credit transactions
    assert credits_app.state.admin_reads == [user["uid"]]


@pytest.mark.parametrize(
    "path, read, filters",
    [
        ("/credits/usage/summary?user_id=u2&project_id=theirs", "get_all_summary",
         {"user_id": "u2", "project_id": "theirs"}),
        ("/credits/usage/providers?user_id=u2", "get_provider_breakdown", {"user_id": "u2", "project_id": None}),
        ("/credits/usage/stages", "get_stage_breakdown", {"user_id": None, "project_id": None}),
        ("/credits/usage/projects?project_id=theirs", "get_project_breakdown",
         {"user_id": None, "project_id": "theirs"}),
        ("/credits/usage/dashboard?user_id=u2", "get_dashboard", {"user_id": "u2", "project_id": None}),
        ("/credits/usage?user_id=u2&provider_id=gemini", "get_usage_breakdown",
         {"user_id": "u2", "provider_id": "gemini"}),
    ],
    ids=["summary", "providers", "stages", "projects", "dashboard", "usage"],
)
def test_a_cross_user_usage_route_goes_on_for_an_admin(credits_app, path, read, filters):
    credits_app.caller["user"] = {"uid": "a1"}
    reply = credits_app.client.get(path)
    assert reply.status_code == 200
    assert credits_app.state.admin_reads == ["a1"]
    [(name, _args, kwargs)] = credits_app.state.calls
    assert name == read
    assert {k: kwargs.get(k) for k in filters} == filters  # an admin's filters reach the read unchanged


@pytest.mark.parametrize(
    "path, read, user_id",
    [
        ("/credits/me", "get_user_summary", "u3"),
        ("/credits/me/dashboard", "get_dashboard", "u3"),
        ("/credits/me/providers?project_id=solo", "get_provider_breakdown", "u3"),
    ],
    ids=["me", "me-dashboard", "me-providers"],
)
def test_the_callers_own_usage_routes_are_unchanged(credits_app, path, read, user_id):
    credits_app.caller["user"] = {"uid": "u3", "role": "user"}
    reply = credits_app.client.get(path)
    assert reply.status_code == 200
    assert credits_app.state.admin_reads == []  # no admin check on the caller's own usage
    [(name, args, kwargs)] = credits_app.state.calls
    assert name == read
    assert user_id in args or kwargs.get("user_id") == user_id  # scoped to the caller


ADMIN_ROUTES = {
    ("POST", "/credits/grants"), ("GET", "/credits/grants"), ("GET", "/credits/balances"),
    ("GET", "/credits/usage/summary"), ("GET", "/credits/usage/providers"), ("GET", "/credits/usage/stages"),
    ("GET", "/credits/usage/projects"), ("GET", "/credits/usage/dashboard"), ("GET", "/credits/usage"),
}
OWN_ROUTES = {
    ("GET", "/credits/me"), ("GET", "/credits/project/{project_id}"), ("GET", "/credits/me/stages"),
    ("GET", "/credits/project/{project_id}/stages"), ("GET", "/credits/me/providers"), ("GET", "/credits/me/projects"),
    ("GET", "/credits/me/dashboard"), ("POST", "/credits/record"),
}


def test_every_admin_credits_route_carries_the_admin_check():
    """The inventory of the credits router: the routes whose docstring says "Admin:" carry ``require_admin``, the
    caller's own routes do not. A new route must be placed in one of the two sets."""
    seen = set()
    for route in credits_routes.router.routes:
        assert isinstance(route, APIRoute)
        [method] = route.methods
        key = (method, route.path)
        seen.add(key)
        guarded = deps.require_admin in [d.call for d in route.dependant.dependencies]
        assert guarded == (key in ADMIN_ROUTES), key
        assert guarded == (route.endpoint.__doc__ or "").startswith("Admin:"), key
    assert seen == ADMIN_ROUTES | OWN_ROUTES


# ------------------------------------------------------------------------------------------------------------ SR-32


def _submit(project_id, source_job_id, user, replace_existing=False):
    return gpu_eval_jobs.submit_gpu_eval_job(
        GpuEvalJobSubmitRequest(project_id=project_id, source_job_id=source_job_id, evaluator="noop",
                                payload={"clip_uid": "c1"}, replace_existing=replace_existing), user)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, source_job_id, user, project_read",
    [
        ("theirs", "j-theirs", STRANGER, "theirs"),
        ("theirs", "j-theirs", FORGED, "theirs"),  # the proxy's role is not trusted
        ("theirs", "j-theirs", OWNER, "theirs"),  # a project owner, but not of this project
        ("theirs", "j-theirs-dup", STRANGER, "theirs"),  # never told another job's earlier evaluations (the 409)
        ("theirs", "a/b", STRANGER, "theirs"),  # the project before the source job
        ("solo", "j-own", EMPTY, "solo"),
        ("ownerless", "j-ownerless", OWNER, "ownerless"),
        ("odd-owner", "j-own", OWNER, "odd-owner"),
        ("gone", "j-own", OWNER, "gone"),
        ("a/b", "j-own", OWNER, None),
        ("..", "j-own", OWNER, None),
        ("", "j-own", OWNER, None),
    ],
    ids=["stranger", "forged-admin-role", "owner-of-another-project", "stranger-duplicate", "stranger-malformed-source",
         "no-uid", "ownerless", "odd-owner", "missing", "malformed-slash", "dot-dot", "empty"],
)
async def test_a_gpu_evaluation_refuses_a_project_that_is_not_the_callers(store, project_id, source_job_id, user,
                                                                          project_read):
    with pytest.raises(HTTPException) as caught:
        await _submit(project_id, source_job_id, user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert store.calls == []  # no job read, no earlier-evaluation lookup, no job written
    assert store.project_reads == ([project_read] if project_read else [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, source_job_id, user, job_read",
    [
        ("solo", "j-theirs", OWNER, True),  # another project's job
        ("solo", "j-theirs-dup", OWNER, True),  # another project's job with an evaluation: 403, not its 409
        ("solo", "j-missing", OWNER, True),
        ("solo", "j-no-project", OWNER, True),
        ("solo", "j-odd-project", OWNER, True),
        ("theirs", "j-own", ADMIN, True),  # an admin too: the source job must be of the requested project
        ("solo", "a/b", OWNER, False),
        ("solo", "..", OWNER, False),
        ("solo", "", OWNER, False),
        ("solo", "x" * 129, OWNER, False),
        ("solo", "j own", OWNER, False),
    ],
    ids=["foreign", "foreign-duplicate", "missing", "project-less", "odd-project", "admin-foreign", "slash", "dot-dot",
         "empty", "too-long", "space"],
)
async def test_a_gpu_evaluation_refuses_a_source_job_that_is_not_of_the_project(store, project_id, source_job_id,
                                                                                user, job_read):
    with pytest.raises(HTTPException) as caught:
        await _submit(project_id, source_job_id, user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN  # the same answer as for another user's project
    assert store.calls == ([("get_job", source_job_id)] if job_read else [])  # nothing written, no 409 lookup
    assert store.project_reads == [project_id]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, source_job_id, user",
    [("solo", "j-own", OWNER), ("theirs", "j-theirs", ADMIN), ("solo", "x" * 128, OWNER)],
    ids=["owner", "admin", "longest-id"],
)
async def test_a_gpu_evaluation_goes_on_for_a_source_job_of_the_callers_project(store, monkeypatch, project_id,
                                                                                source_job_id, user):
    monkeypatch.setitem(JOBS, "x" * 128, SimpleNamespace(id="x" * 128, project_id="solo"))
    reply = await _submit(project_id, source_job_id, user)

    assert reply.job_id == "new-eval"
    assert store.project_reads == [project_id]
    assert store.calls == [("get_job", source_job_id),
                           ("create_gpu_eval_job", project_id, source_job_id, user.uid)]


@pytest.mark.asyncio
async def test_the_owner_still_gets_the_duplicate_answer_for_a_job_of_their_project(store):
    with pytest.raises(HTTPException) as caught:
        await _submit("solo", "j-own-dup", OWNER)

    assert caught.value.status_code == 409
    assert caught.value.detail["existing_jobs"] == [{"job_id": "e-own", "status": "completed"}]
    assert caught.value.detail["source_job_id"] == "j-own-dup"


@pytest.mark.asyncio
async def test_the_owner_may_still_re_evaluate_a_job_of_their_project_deliberately(store):
    reply = await _submit("solo", "j-own-dup", OWNER, replace_existing=True)
    assert reply.job_id == "new-eval"
    assert store.calls[-1] == ("create_gpu_eval_job", "solo", "j-own-dup", "u1")

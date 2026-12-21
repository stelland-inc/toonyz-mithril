"""Phase 0 P0-4j (SR-31, SR-32): who may read the cross-user credit usage, and who may start a GPU evaluation.

SR-31: the six cross-user usage routes on the credits router are an admin's by ``mithrilUsers`` (``require_admin``),
never by the role the proxy forwards, checked before any read of the credit transactions. The routes that answer for
the caller's own usage are unchanged.

SR-32: the GPU-evaluation submit route checks the request's project (``require_project_access``'s rule: its owner, or
an admin by ``mithrilUsers``) and then that the source job is a stored job of that project, before it looks for an
earlier evaluation (the 409 answer), writes the job doc or lets the poller queue it. A missing, malformed or another
project's source job gets the same refusal as another user's project.

Phase 0 P0-4k: the route is an admin's only since SR-35, so the SR-32 checks are pinned for an admin; a project owner
now gets the admin refusal (``test_p0_4k_access.py`` holds the rest of SR-35). P4j-R-L2: every SR-32 case goes through
the app (``TestClient``), so the route's dependencies and request parsing are on the tested path and every id the
route compares is one it parsed from the request, never the test's own string object.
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

    async def get_human_review(job_id, gate):
        state.calls.append(("get_human_review", job_id, gate))
        return None

    queue = SimpleNamespace(get_job=get_job, create_gpu_eval_job=create_gpu_eval_job, get_human_review=get_human_review)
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
    # Handoff open item: the caller's own balance check before a draw the page's server makes.
    ("POST", "/credits/spend-check"),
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
# Since P0-4k (SR-35) the submit route is an admin's only; the SR-32 checks run after that, so they are pinned for an
# admin here, through the app.

ADMIN_ONLY = {"detail": "Admin only"}


@pytest.fixture
def gpu_app(store):
    application = FastAPI()
    application.include_router(gpu_eval_jobs.router)
    caller = {}
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(**caller["user"])
    return SimpleNamespace(client=TestClient(application, raise_server_exceptions=False), caller=caller, state=store)


def _submit(app, project_id, source_job_id, user, replace_existing=False):
    app.caller["user"] = {"uid": user.uid, "role": user.role}
    return app.client.post("/gpu-eval-jobs/submit", json={
        "project_id": project_id, "source_job_id": source_job_id, "evaluator": "noop",
        "payload": {"clip_uid": "c1"}, "replace_existing": replace_existing,
    })


@pytest.mark.parametrize(
    "project_id, source_job_id, user",
    [
        ("theirs", "j-theirs", STRANGER),
        ("theirs", "j-theirs", FORGED),  # the proxy's role is not trusted
        ("solo", "j-own", OWNER),  # the project's own owner: no longer enough (SR-35)
        ("theirs", "j-theirs-dup", STRANGER),  # never told another job's earlier evaluations (the 409)
        ("solo", "j-own", EMPTY),
        ("gone", "a/b", OWNER),
    ],
    ids=["stranger", "forged-admin-role", "project-owner", "stranger-duplicate", "no-uid", "missing-malformed"],
)
def test_a_gpu_evaluation_refuses_anyone_but_an_admin_before_any_read(gpu_app, project_id, source_job_id, user):
    reply = _submit(gpu_app, project_id, source_job_id, user)

    assert reply.status_code == 403
    assert reply.json() == ADMIN_ONLY  # one answer, whatever the request names
    assert gpu_app.state.calls == []  # no job read, no earlier-evaluation lookup, no job written
    assert gpu_app.state.project_reads == []
    assert gpu_app.state.admin_reads == [user.uid]


@pytest.mark.parametrize(
    "project_id, project_read",
    [("gone", True), ("a/b", False), ("..", False), ("", False), ("x" * 129, False)],
    ids=["missing", "malformed-slash", "dot-dot", "empty", "too-long"],
)
def test_a_gpu_evaluation_refuses_an_admin_a_project_that_does_not_exist(gpu_app, project_id, project_read):
    reply = _submit(gpu_app, project_id, "j-own", ADMIN)

    assert reply.status_code == 403
    assert reply.json() == {"detail": FORBIDDEN}
    assert gpu_app.state.calls == []
    assert gpu_app.state.project_reads == ([project_id] if project_read else [])


@pytest.mark.parametrize(
    "project_id, source_job_id, job_read",
    [
        ("solo", "j-theirs", True),  # another project's job
        ("solo", "j-theirs-dup", True),  # another project's job with an evaluation: 403, not its 409
        ("solo", "j-missing", True),
        ("solo", "j-no-project", True),
        ("solo", "j-odd-project", True),
        ("theirs", "j-own", True),  # the source job must be of the requested project
        ("solo", "a/b", False),
        ("solo", "..", False),
        ("solo", "", False),
        ("solo", "x" * 129, False),
        ("solo", "j own", False),
    ],
    ids=["foreign", "foreign-duplicate", "missing", "project-less", "odd-project", "other-project", "slash", "dot-dot",
         "empty", "too-long", "space"],
)
def test_a_gpu_evaluation_refuses_a_source_job_that_is_not_of_the_project(gpu_app, project_id, source_job_id,
                                                                          job_read):
    reply = _submit(gpu_app, project_id, source_job_id, ADMIN)

    assert reply.status_code == 403
    assert reply.json() == {"detail": FORBIDDEN}  # the same answer as for a project that does not exist
    assert gpu_app.state.calls == ([("get_job", source_job_id)] if job_read else [])  # nothing written, no 409 lookup
    assert gpu_app.state.project_reads == [project_id]


@pytest.mark.parametrize(
    "project_id, source_job_id",
    [("solo", "j-own"), ("theirs", "j-theirs"), ("ownerless", "j-ownerless"), ("solo", "x" * 128)],
    ids=["one-project", "another-project", "ownerless", "longest-id"],
)
def test_a_gpu_evaluation_goes_on_for_an_admin_and_a_source_job_of_the_project(gpu_app, monkeypatch, project_id,
                                                                               source_job_id):
    monkeypatch.setitem(JOBS, "x" * 128, SimpleNamespace(id="x" * 128, project_id="solo"))
    reply = _submit(gpu_app, project_id, source_job_id, ADMIN)

    assert reply.status_code == 200
    assert reply.json()["job_id"] == "new-eval"
    assert gpu_app.state.project_reads == [project_id]
    assert gpu_app.state.calls == [("get_job", source_job_id),
                                   ("create_gpu_eval_job", project_id, source_job_id, ADMIN.uid)]


def test_an_admin_still_gets_the_duplicate_answer_for_a_job_of_the_project(gpu_app):
    reply = _submit(gpu_app, "solo", "j-own-dup", ADMIN)

    assert reply.status_code == 409
    assert reply.json()["detail"]["existing_jobs"] == [{"job_id": "e-own", "status": "completed"}]
    assert reply.json()["detail"]["source_job_id"] == "j-own-dup"


def test_an_admin_may_still_re_evaluate_an_unreviewed_job_deliberately(gpu_app):
    reply = _submit(gpu_app, "solo", "j-own-dup", ADMIN, replace_existing=True)

    assert reply.status_code == 200
    assert reply.json()["job_id"] == "new-eval"
    assert gpu_app.state.calls[-2:] == [("get_human_review", "j-own-dup", "noop"),
                                        ("create_gpu_eval_job", "solo", "j-own-dup", "a1")]

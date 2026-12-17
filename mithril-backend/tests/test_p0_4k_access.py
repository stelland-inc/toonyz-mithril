"""Phase 0 P0-4k (SR-34, SR-35, P4j-R-L1): what the credit ledger may book, and what a GPU evaluation may make the GPU
host do.

SR-34: the direct-cost record route takes whole, non-negative, bounded counts, a job type and provider that are one
key segment, and a cost kind of ``text`` or ``image``; the row names the request's project only when the caller may use
it, otherwise ``unknown`` (the cost is never dropped). The credit service refuses a negative or non-finite cost, and a
zero or non-finite grant, before any write, whoever calls it. The spend check refuses a margin that is not a finite
number. The admin grant route takes a finite amount within ``MAX_GRANT_USD``.

SR-35: the GPU-evaluation submit route is an admin's only (``mithrilUsers``), before any read; the payload is the
server's: a known evaluator, at most ``MAX_PAYLOAD_BYTES``; the intent evaluation fetches the source job's own render
from the videos CDN, never the request's address, with 1 to ``MAX_INTENT_FRAMES`` frames; the identity evaluation's
frame addresses must be stored files of the project and are rebuilt by the server; a reviewed verdict is never
replaced, at the route nor in the worker.

P4j-R-L1: the GPU-evaluation status and cancel routes answer only the evaluation's submitter.

Every route case goes through the app (``TestClient``), so ids the route compares are ones it parsed.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import anyio
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.api.rc3_access as access
import app.api.video_job_access as video_job_access
from app.api import deps
from app.api.routes import credits as credits_routes
from app.api.routes import gpu_eval_jobs
from app.core import credit_limit
from app.models.job import JobDocument, JobStatus, JobType
from app.services.credits import CreditsService
from app.workers.handlers import gpu_eval_generation

ADMINS = {"a1"}
PROJECTS = {"solo": {"ownerId": "u1"}, "theirs": {"ownerId": "u2"}, "ownerless": {}}
FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}
CDN = "cdn.example.com"
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


@pytest.fixture
def store(monkeypatch):
    """Projects and ``mithrilUsers``, each read recorded."""
    state = SimpleNamespace(project_reads=[], admin_reads=[], calls=[], reviews={}, jobs={})

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    return state


def _client(router, store):
    application = FastAPI()
    application.include_router(router)
    caller = {}
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(**caller["user"])
    return SimpleNamespace(client=TestClient(application, raise_server_exceptions=False), caller=caller, state=store)


# ------------------------------------------------------------------------------------------------------------ SR-34


@pytest.fixture
def record_app(store, monkeypatch):
    async def record_credit(**kwargs):
        store.calls.append(("record_credit", kwargs))

    monkeypatch.setattr(credits_routes, "get_credits_service", lambda: SimpleNamespace(record_credit=record_credit))
    app = _client(credits_routes.router, store)
    app.caller["user"] = {"uid": "u1"}
    return app


def _record(app, **body):
    return app.client.post("/credits/record", json={"job_type": "bg_analyze", "model": "gemini-3.8-flash", **body})


@pytest.mark.parametrize(
    "body",
    [
        # The reviewer's probe: a negative count booked a negative cost against another user's project.
        {"input_tokens": -1_000_000_000, "project_id": "theirs"},
        {"input_tokens": -1},
        {"output_tokens": -1},
        {"thinking_tokens": -1},
        {"input_tokens": 10_000_001},
        {"output_tokens": 10_000_001},
        {"thinking_tokens": 10_000_001},
        {"input_tokens": 1.5},
        {"input_tokens": "lots"},
        {"cost_kind": "video"},
        {"job_type": "a.b"},
        {"job_type": "a/b"},
        {"job_type": ""},
        {"job_type": "x" * 65},
        {"provider_id": "gemini.total_usd"},
        {"provider_id": "a b"},
        {"model": "m" * 129},
        {"project_id": "p" * 129},
    ],
    ids=["probe", "neg-input", "neg-output", "neg-thinking", "big-input", "big-output", "big-thinking", "fraction",
         "text", "cost-kind", "job-type-dot", "job-type-slash", "job-type-empty", "job-type-long", "provider-dot",
         "provider-space", "model-long", "project-long"],
)
def test_the_record_route_refuses_a_count_or_label_out_of_bounds_and_books_nothing(record_app, body):
    reply = _record(record_app, **body)

    assert reply.status_code == 422
    assert record_app.state.calls == []
    assert record_app.state.project_reads == []


def test_the_record_route_books_a_non_negative_cost_at_the_largest_counts(record_app):
    top = credits_routes.MAX_REPORTED_TOKENS
    reply = _record(record_app, input_tokens=top, output_tokens=top, thinking_tokens=top)

    assert reply.status_code == 200
    [(_, booked)] = record_app.state.calls
    assert booked["cost_usd"] > 0
    assert booked["user_id"] == "u1"
    assert reply.json() == {"recorded": True, "cost_usd": round(booked["cost_usd"], 6)}


def test_the_record_route_books_a_zero_count_call_at_zero(record_app):
    reply = _record(record_app)

    assert reply.status_code == 200
    [(_, booked)] = record_app.state.calls
    assert booked["cost_usd"] == 0


def test_the_record_route_books_an_image_at_its_list_price(record_app):
    reply = _record(record_app, job_type="character_sheet_master", provider_id="gemini", cost_kind="image")

    assert reply.status_code == 200
    [(_, booked)] = record_app.state.calls
    assert booked["cost_usd"] == pytest.approx(0.134)


@pytest.mark.parametrize(
    "user, project_id, booked_as",
    [
        ("u1", "solo", "solo"),  # the caller's own project
        ("a1", "theirs", "theirs"),  # an admin, by mithrilUsers
        ("u1", "theirs", "unknown"),  # another user's project
        ("u1", "ownerless", "unknown"),
        ("u1", "gone", "unknown"),
        ("u1", "a/b", "unknown"),
        ("u1", "..", "unknown"),
        ("u1", "unknown", "unknown"),
        ("u1", None, "unknown"),
        ("u1", "", "unknown"),
    ],
    ids=["own", "admin", "foreign", "ownerless", "missing", "slash", "dot-dot", "literal-unknown", "none", "empty"],
)
def test_the_record_route_names_only_a_project_the_caller_may_use(record_app, user, project_id, booked_as):
    record_app.caller["user"] = {"uid": user, "role": "admin" if user == "u1" else None}  # the forwarded role is moot
    reply = _record(record_app, input_tokens=1000, project_id=project_id)

    assert reply.status_code == 200
    [(_, booked)] = record_app.state.calls
    assert booked["project_id"] == booked_as
    assert booked["user_id"] == user  # always the caller's row
    assert booked["cost_usd"] > 0  # the cost is never dropped


def test_the_record_route_answers_the_same_for_another_users_project_and_a_missing_one(record_app):
    replies = [_record(record_app, input_tokens=1000, project_id=p).json() for p in ("theirs", "gone", "solo")]
    assert replies[0] == replies[1] == replies[2]


@pytest.mark.parametrize(
    "cost", [-0.01, -1500.0, float("nan"), float("inf"), float("-inf"), True, "1", None],
    ids=["cent", "probe", "nan", "inf", "neg-inf", "bool", "text", "none"],
)
def test_the_credit_service_refuses_a_cost_that_would_credit_the_balance_before_any_write(cost):
    service = CreditsService.__new__(CreditsService)
    service.db = MagicMock()

    with pytest.raises(ValueError):
        anyio.run(lambda: service.record_credit(user_id="u1", project_id="solo", job_id="j", job_type="t",
                                                provider_id="gemini", cost_usd=cost, update_job_doc=False))
    assert service.db.mock_calls == []  # no ledger row, no total, no global stats


@pytest.mark.parametrize("cost", [0, 0.0, 0.039, 265])
def test_the_credit_service_admits_a_finite_non_negative_cost(cost):
    from app.services.credits import bookable_usd

    assert bookable_usd(cost)


@pytest.mark.parametrize(
    "amount", [0, 0.0, float("nan"), float("inf"), float("-inf"), True, "5"],
    ids=["zero", "zero-float", "nan", "inf", "neg-inf", "bool", "text"],
)
def test_the_credit_service_refuses_a_grant_that_is_not_a_finite_amount_before_any_write(amount):
    service = CreditsService.__new__(CreditsService)
    service.db = MagicMock()

    with pytest.raises(ValueError):
        anyio.run(lambda: service.grant("u2", amount, "", "a1"))
    assert service.db.mock_calls == []


@pytest.mark.parametrize("amount", [-5.0, 0.01, 100])
def test_the_credit_service_admits_a_finite_grant_or_correction(amount):
    from app.services.credits import grantable_usd

    assert grantable_usd(amount)


@pytest.fixture
def grant_app(store, monkeypatch):
    async def grant(user_id, amount_usd, note, granted_by):
        store.calls.append(("grant", user_id, amount_usd, granted_by))
        return {"amount_usd": amount_usd}

    monkeypatch.setattr(credits_routes, "get_credits_service", lambda: SimpleNamespace(grant=grant))
    app = _client(credits_routes.router, store)
    app.caller["user"] = {"uid": "a1"}
    return app


@pytest.mark.parametrize(
    "raw",
    [
        '{"user_id": "u2", "amount_usd": NaN}',
        '{"user_id": "u2", "amount_usd": Infinity}',
        '{"user_id": "u2", "amount_usd": -Infinity}',
        '{"user_id": "u2", "amount_usd": 10000.01}',
        '{"user_id": "u2", "amount_usd": -10000.01}',
        '{"user_id": "u2", "amount_usd": 0}',
    ],
    ids=["nan", "inf", "neg-inf", "too-big", "too-small", "zero"],
)
def test_the_grant_route_refuses_an_amount_that_is_not_finite_or_out_of_bounds(grant_app, raw):
    reply = grant_app.client.post("/credits/grants", content=raw, headers={"content-type": "application/json"})

    # FastAPI's validation answer echoes the input, and a non-finite one cannot be written as JSON, so those three come
    # back as a 500 rather than a 422; either way nothing is granted (before P0-4k the grant was booked).
    assert reply.status_code == (500 if any(w in raw for w in ("NaN", "Infinity")) else 422)
    assert grant_app.state.calls == []


@pytest.mark.parametrize("amount", [10_000.0, -10_000.0, 25.0, -3.5])
def test_the_grant_route_takes_a_finite_amount_within_bounds(grant_app, amount):
    reply = grant_app.client.post("/credits/grants", json={"user_id": "u2", "amount_usd": amount})

    assert reply.status_code == 200
    assert grant_app.state.calls == [("grant", "u2", amount, "a1")]


@pytest.mark.parametrize(
    "doc",
    [
        {"granted_usd": float("nan"), "total_used_usd": 0.0},
        {"granted_usd": 5.0, "total_used_usd": float("nan")},
        {"granted_usd": 5.0, "total_used_usd": 0.0, "baseline_used_usd": float("nan")},
        {"granted_usd": float("inf"), "total_used_usd": 0.0},
        {"granted_usd": 5.0, "total_used_usd": float("-inf")},
    ],
    ids=["nan-grant", "nan-used", "nan-baseline", "inf-grant", "neg-inf-used"],
)
def test_the_spend_check_refuses_a_balance_that_is_not_a_finite_number(doc):
    decision = credit_limit.check(doc, is_admin=False, estimate=0.10)
    assert decision.allowed is False
    assert decision.code == "balance_too_low"


def test_the_spend_check_refuses_a_non_finite_estimate_or_commitment():
    doc = {"granted_usd": 5.0, "total_used_usd": 0.0}
    assert credit_limit.check(doc, False, float("nan")).allowed is False
    assert credit_limit.check(doc, False, 0.1, committed=float("nan")).allowed is False
    assert credit_limit.check(doc, False, 0.1).allowed is True  # a finite balance still fits
    assert credit_limit.check({"granted_usd": float("nan")}, True, 0.1).allowed is True  # admins always pass (S10a)


# ------------------------------------------------------------------------------------------------------------ SR-35


def _job(job_id, project_id, **fields):
    return JobDocument(id=job_id, type=fields.pop("type", JobType.VIDEO), project_id=project_id, scene_index=0,
                       clip_index=0, provider_id="", prompt="", aspect_ratio="", status=JobStatus.COMPLETED,
                       created_at=NOW, updated_at=NOW, user_id=fields.pop("user_id", "u1"), **fields)


JOBS = {
    "render": _job("render", "solo", s3_file_name="seedance_123_abc.mp4"),
    "render-in-project": _job("render-in-project", "solo", s3_file_name="mithril/solo/clips/c1.mp4"),
    "render-of-other": _job("render-of-other", "solo", s3_file_name="mithril/theirs/clips/c1.mp4"),
    "render-odd-key": _job("render-odd-key", "solo", s3_file_name="mithril/solo/../theirs/c1.mp4"),
    "render-admin-key": _job("render-admin-key", "solo", s3_file_name="anime-bg/x.png"),
    "no-render": _job("no-render", "solo"),
    "theirs-render": _job("theirs-render", "theirs", s3_file_name="seedance_9_t.mp4"),
}


@pytest.fixture
def gpu_app(store, monkeypatch):
    async def get_job(job_id):
        store.calls.append(("get_job", job_id))
        return store.jobs.get(job_id, JOBS.get(job_id))

    async def get_human_review(job_id, gate):
        store.calls.append(("get_human_review", job_id, gate))
        return store.reviews.get((job_id, gate))

    async def create_gpu_eval_job(request, user_id):
        store.calls.append(("create_gpu_eval_job", request.project_id, request.source_job_id, user_id))
        store.created = request
        return SimpleNamespace(id="new-eval", status=JobStatus.PENDING, created_at=NOW)

    async def mark_cancellation_requested(job_id):
        store.calls.append(("mark_cancellation_requested", job_id))
        return True

    queue = SimpleNamespace(get_job=get_job, get_human_review=get_human_review,
                            create_gpu_eval_job=create_gpu_eval_job,
                            mark_cancellation_requested=mark_cancellation_requested)
    monkeypatch.setattr(gpu_eval_jobs, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(video_job_access, "get_settings", lambda: SimpleNamespace(cloudfront_domain=CDN))
    return _client(gpu_eval_jobs.router, store)


def _evaluate(app, evaluator="intent", payload=None, source_job_id="render", project_id="solo", uid="a1",
              replace_existing=False, role=None):
    app.caller["user"] = {"uid": uid, "role": role}
    return app.client.post("/gpu-eval-jobs/submit", json={
        "project_id": project_id, "source_job_id": source_job_id, "evaluator": evaluator,
        "payload": payload if payload is not None else {}, "replace_existing": replace_existing,
    })


def _invalid(message):
    return {"detail": {"code": "invalid_payload", "message": message}}


@pytest.mark.parametrize(
    "uid, role",
    [("u1", None), ("u1", "admin"), ("u3", "user"), ("", None)],
    ids=["project-owner", "owner-forged-admin-role", "stranger", "no-uid"],
)
@pytest.mark.parametrize(
    "payload",
    [{"video_url": "http://169.254.169.254/latest/meta-data/"}, {"frame_count": 10**9}, {}],
    ids=["metadata-url", "huge-frames", "empty"],
)
def test_a_gpu_evaluation_is_an_admins_only_whatever_the_payload(gpu_app, uid, role, payload):
    reply = _evaluate(gpu_app, payload=payload, uid=uid, role=role)

    assert reply.status_code == 403
    assert reply.json() == {"detail": "Admin only"}  # not a 422: the payload is never looked at
    assert gpu_app.state.calls == []
    assert gpu_app.state.project_reads == []


def test_only_the_submit_route_carries_the_admin_check():
    guarded = {
        route.path: deps.require_admin in [d.call for d in route.dependant.dependencies]
        for route in gpu_eval_jobs.router.routes if isinstance(route, APIRoute)
    }
    assert guarded == {"/gpu-eval-jobs/submit": True, "/gpu-eval-jobs/{job_id}/status": False,
                       "/gpu-eval-jobs/{job_id}/cancel": False}


@pytest.mark.parametrize(
    "client_url",
    [None, "http://169.254.169.254/latest/meta-data/", "https://cdn.example.com/seedance_9_t.mp4",
     "https://evil.example.com/x.mp4"],
    ids=["none", "metadata", "another-projects-render", "foreign-host"],
)
def test_the_intent_evaluation_fetches_the_source_jobs_own_render_not_the_requests_address(gpu_app, client_url):
    payload = {"prose_label": {"opening_shot": "close_up"}, "characters": ["AREL"]}
    if client_url:
        payload["video_url"] = client_url
    reply = _evaluate(gpu_app, payload=payload)

    assert reply.status_code == 200
    assert gpu_app.state.created.payload["video_url"] == f"https://{CDN}/seedance_123_abc.mp4"
    assert gpu_app.state.created.payload["prose_label"] == {"opening_shot": "close_up"}


def test_the_intent_evaluation_reads_a_render_kept_under_its_project(gpu_app):
    reply = _evaluate(gpu_app, source_job_id="render-in-project")

    assert reply.status_code == 200
    assert gpu_app.state.created.payload["video_url"] == f"https://{CDN}/mithril/solo/clips/c1.mp4"


@pytest.mark.parametrize("source_job_id", ["no-render", "render-of-other", "render-odd-key", "render-admin-key"])
def test_the_intent_evaluation_refuses_a_source_job_without_a_render_of_its_own(gpu_app, source_job_id):
    reply = _evaluate(gpu_app, source_job_id=source_job_id)

    assert reply.status_code == 422
    assert reply.json() == _invalid("The source job has no stored video this evaluation can read")
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_the_intent_evaluation_is_refused_when_no_videos_cdn_is_configured(gpu_app, monkeypatch):
    monkeypatch.setattr(video_job_access, "get_settings", lambda: SimpleNamespace(cloudfront_domain=""))
    reply = _evaluate(gpu_app)

    assert reply.status_code == 422
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


@pytest.mark.parametrize("frame_count", [0, -1, 33, 10**9, True, 1.5, "16", [16]])
def test_the_intent_evaluation_refuses_a_frame_count_out_of_bounds(gpu_app, frame_count):
    reply = _evaluate(gpu_app, payload={"frame_count": frame_count})

    assert reply.status_code == 422
    assert reply.json() == _invalid("frame_count must be a whole number from 1 to 32")
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


@pytest.mark.parametrize("frame_count", [1, 16, 32, None])
def test_the_intent_evaluation_takes_a_frame_count_within_bounds(gpu_app, frame_count):
    payload = {} if frame_count is None else {"frame_count": frame_count}
    reply = _evaluate(gpu_app, payload=payload)

    assert reply.status_code == 200
    assert gpu_app.state.created.payload.get("frame_count") == frame_count


@pytest.mark.parametrize("evaluator", ["", "unknown", "judge_gate4", "../intent"])
def test_an_unknown_evaluator_is_refused(gpu_app, evaluator):
    reply = _evaluate(gpu_app, evaluator=evaluator)

    assert reply.status_code == 422
    assert reply.json() == _invalid("Unknown evaluator")
    assert [c[0] for c in gpu_app.state.calls] == ["get_job"]


def test_a_payload_larger_than_the_bound_is_refused(gpu_app):
    reply = _evaluate(gpu_app, evaluator="noop", payload={"blob": "x" * gpu_eval_jobs.MAX_PAYLOAD_BYTES})

    assert reply.status_code == 422
    assert reply.json() == _invalid("The payload is too large or malformed")
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_a_payload_at_the_bound_is_taken(gpu_app):
    filler = gpu_eval_jobs.MAX_PAYLOAD_BYTES - len(json.dumps({"blob": ""}))
    reply = _evaluate(gpu_app, evaluator="noop", payload={"blob": "x" * filler})

    assert reply.status_code == 200


@pytest.mark.parametrize("size, taken", [(65_536, True), (65_537, False)])
def test_the_payload_bound_is_64_kib_of_json(gpu_app, size, taken):
    """Phase 0 close-out (P4k-R-L7): the bound's value is pinned here by literals, not read from the constant, so a
    wider bound (the reviewer's mutant R09: 64 MiB) fails."""
    payload = {"blob": "x" * (size - len(json.dumps({"blob": ""})))}
    assert len(json.dumps(payload).encode("utf-8")) == size

    reply = _evaluate(gpu_app, evaluator="noop", payload=payload)

    if taken:
        assert reply.status_code == 200
    else:
        assert reply.status_code == 422
        assert reply.json() == _invalid("The payload is too large or malformed")
        assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_a_payload_with_a_non_finite_number_is_refused(gpu_app):
    gpu_app.caller["user"] = {"uid": "a1"}
    raw = ('{"project_id": "solo", "source_job_id": "render", "evaluator": "noop", '
           '"payload": {"score": NaN}}')
    reply = gpu_app.client.post("/gpu-eval-jobs/submit", content=raw, headers={"content-type": "application/json"})

    assert reply.status_code == 422
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://evil.example.com/mithril/solo/f.png",
        f"https://{CDN}/mithril/theirs/frames/f.png",  # another project's file on our CDN
        f"https://{CDN}/anime-bg/f.png",  # an admin-only folder
        f"https://{CDN}/mithril/solo/f.png?x=1",
        f"http://{CDN}/mithril/solo/f.png",
        f"https://{CDN}:8443/mithril/solo/f.png",
        f"https://{CDN}/mithril/solo/%2e%2e/theirs/f.png",
        7,
    ],
    ids=["metadata", "foreign-host", "other-project", "admin-folder", "query", "http", "port", "encoded-dot-dot",
         "not-text"],
)
def test_the_identity_evaluation_refuses_a_frame_address_that_is_not_a_file_of_the_project(gpu_app, url):
    reply = _evaluate(gpu_app, evaluator="identity", payload={"shots": [], "frames": {"c1": url}})

    assert reply.status_code == 422
    assert reply.json() == _invalid("A frame address is not a stored file of this project")
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_the_identity_evaluation_fetches_the_address_the_server_rebuilds(gpu_app):
    frames = {"c1": f"https://{CDN.upper()}/mithril/solo/frames/a%20b.png", "c2": f"https://{CDN}/seedance_123_abc.mp4"}
    reply = _evaluate(gpu_app, evaluator="identity", payload={"shots": [{"clip_uid": "c1"}], "frames": frames})

    assert reply.status_code == 200
    assert gpu_app.state.created.payload["frames"] == {
        "c1": f"https://{CDN}/mithril/solo/frames/a%20b.png", "c2": f"https://{CDN}/seedance_123_abc.mp4",
    }
    assert gpu_app.state.created.payload["shots"] == [{"clip_uid": "c1"}]


@pytest.mark.parametrize(
    "payload",
    [
        {"shots": [{}] * 201},
        {"frames": {f"c{i}": f"https://{CDN}/mithril/solo/{i}.png" for i in range(201)}},
        {"shots": {"not": "a list"}},
        {"frames": ["not", "a", "map"]},
    ],
    ids=["too-many-shots", "too-many-frames", "shots-not-list", "frames-not-map"],
)
def test_the_identity_evaluation_refuses_a_payload_out_of_bounds(gpu_app, payload):
    reply = _evaluate(gpu_app, evaluator="identity", payload=payload)

    assert reply.status_code == 422
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_the_identity_evaluation_takes_the_most_frames(gpu_app):
    frames = {f"c{i}": f"https://{CDN}/mithril/solo/{i}.png" for i in range(200)}
    reply = _evaluate(gpu_app, evaluator="identity", payload={"shots": [{}] * 200, "frames": frames})

    assert reply.status_code == 200


def test_a_reviewed_verdict_is_not_replaced(gpu_app):
    gpu_app.state.reviews[("render", "intent")] = {"decision": "agree"}
    reply = _evaluate(gpu_app, replace_existing=True)

    assert reply.status_code == 409
    assert reply.json() == {"detail": {"code": "reviewed", "message": (
        "This job's verdict for the evaluator has a human review; it is not replaced")}}
    assert "create_gpu_eval_job" not in [c[0] for c in gpu_app.state.calls]


def test_a_review_of_another_evaluator_does_not_stop_a_re_evaluation(gpu_app):
    gpu_app.state.reviews[("render", "identity")] = {"decision": "agree"}
    reply = _evaluate(gpu_app, replace_existing=True)

    assert reply.status_code == 200
    assert gpu_app.state.calls[-2:] == [("get_human_review", "render", "intent"),
                                        ("create_gpu_eval_job", "solo", "render", "a1")]


def test_a_first_evaluation_does_not_read_the_reviews(gpu_app):
    gpu_app.state.reviews[("render", "intent")] = {"decision": "agree"}
    reply = _evaluate(gpu_app)  # no replace: the store's own duplicate rule answers (409 with the earlier job)

    assert reply.status_code == 200
    assert "get_human_review" not in [c[0] for c in gpu_app.state.calls]


# The worker: a reviewed verdict is never replaced, whoever wrote the evaluation doc.


class _Queue:
    def __init__(self, job, reviews=None):
        self.job, self.reviews, self.verdicts, self.updates = job, dict(reviews or {}), {}, []

    async def get_job(self, job_id):
        return self.job if job_id == self.job.id else None

    async def get_human_review(self, job_id, gate):
        return self.reviews.get((job_id, gate))

    async def update_job_status(self, job_id, status, **kwargs):
        self.updates.append((status, kwargs))

    async def update_gpu_eval_job(self, job_id, status, verdict=None, error=None):
        self.updates.append((status, {"verdict": verdict}))

    async def write_judge_verdict(self, job_id, gate, verdict_doc):
        self.verdicts[(job_id, gate)] = verdict_doc


def _eval_job():
    return _job("e1", "solo", type=JobType.GPU_EVAL, gpu_eval_source_job_id="render", gpu_eval_evaluator="noop",
                gpu_eval_payload={})


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setattr(gpu_eval_generation, "resolve_gate", lambda name: (True, 1.0))
    ran = []

    async def evaluator(payload):
        ran.append(payload)
        return {"verdict": "not_applicable", "reason": "test", "model": None, "details": {}}

    monkeypatch.setitem(gpu_eval_generation.EVALUATORS, "noop", evaluator)

    def use(queue):
        monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: queue)
        return queue

    return SimpleNamespace(ran=ran, use=use)


def test_the_worker_does_not_spend_the_gpu_on_a_reviewed_verdict(worker):
    queue = worker.use(_Queue(_eval_job(), {("render", "noop"): {"decision": "agree"}}))
    result = anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    assert result["skipped"] == "reviewed"
    assert worker.ran == []
    assert queue.verdicts == {}


def test_the_worker_discards_a_verdict_when_a_review_lands_while_it_runs(worker, monkeypatch):
    queue = worker.use(_Queue(_eval_job()))

    async def evaluator(payload):
        queue.reviews[("render", "noop")] = {"decision": "agree"}
        return {"verdict": "not_applicable", "reason": "test", "model": None, "details": {}}

    monkeypatch.setitem(gpu_eval_generation.EVALUATORS, "noop", evaluator)
    result = anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    assert result["skipped"] == "reviewed"
    assert queue.verdicts == {}


def test_the_worker_writes_an_unreviewed_verdict(worker):
    queue = worker.use(_Queue(_eval_job(), {("render", "intent"): {"decision": "agree"}}))
    anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    assert list(queue.verdicts) == [("render", "noop")]


@pytest.mark.parametrize(
    "value, frames",
    [(None, 16), (0, 16), (-5, 16), ("16", 16), (True, 16), (float("nan"), 16), (1, 1), (32, 32), (33, 32),
     (10**9, 32), (float("inf"), 32), (7.9, 7)],
)
def test_the_intent_evaluator_caps_the_frame_count_it_is_given(value, frames):
    assert gpu_eval_generation._intent_frame_count(value) == frames


def test_the_intent_evaluator_extracts_at_most_the_cap(monkeypatch):
    from app.services import local_vlm
    from app.workers.handlers import video_technical_qc

    asked = []
    monkeypatch.setattr(local_vlm, "is_available", lambda: True)

    async def download(url, dest):
        with open(dest, "wb") as handle:
            handle.write(b"fake")

    monkeypatch.setattr(video_technical_qc, "_download_video", download)
    monkeypatch.setattr(video_technical_qc, "_run_ffprobe", lambda path: SimpleNamespace(duration_seconds=5.0))
    monkeypatch.setattr(video_technical_qc, "_extract_frames", lambda path, ts: asked.append(len(ts)) or [b"j"] * len(ts))
    monkeypatch.setattr(local_vlm, "predict", lambda frames, prompt: "close_up")
    # 1000, not a billion: before the cap the evaluator built one timestamp per asked frame.
    anyio.run(gpu_eval_generation._intent_evaluator, {"video_url": "https://x/y.mp4", "frame_count": 1000,
                                                      "prose_label": {"opening_shot": "close_up"}})

    assert asked == [gpu_eval_generation.MAX_INTENT_FRAMES]


# ------------------------------------------------------------------------------------------------------------ P4j-R-L1

EVALS = {
    "e-u1": _job("e-u1", "solo", type=JobType.GPU_EVAL, user_id="u1"),
    "v-u1": _job("v-u1", "solo", user_id="u1"),
}


@pytest.mark.parametrize("action", ["status", "cancel"])
@pytest.mark.parametrize(
    "uid, role", [("u2", None), ("u2", "admin"), ("a1", None), ("", None)],
    ids=["another-user", "forged-admin-role", "admin-not-submitter", "no-uid"],
)
def test_status_and_cancel_answer_only_the_evaluations_submitter(gpu_app, action, uid, role):
    gpu_app.state.jobs.update(EVALS)
    gpu_app.caller["user"] = {"uid": uid, "role": role}
    reply = (gpu_app.client.get("/gpu-eval-jobs/e-u1/status") if action == "status"
             else gpu_app.client.post("/gpu-eval-jobs/e-u1/cancel"))

    assert reply.status_code == 403
    assert reply.json() == {"detail": "You do not have access to this job"}
    assert "mark_cancellation_requested" not in [c[0] for c in gpu_app.state.calls]


@pytest.mark.parametrize("action", ["status", "cancel"])
def test_status_and_cancel_go_on_for_the_submitter(gpu_app, action):
    gpu_app.state.jobs.update(EVALS)
    gpu_app.caller["user"] = {"uid": "u1"}
    reply = (gpu_app.client.get("/gpu-eval-jobs/e-u1/status") if action == "status"
             else gpu_app.client.post("/gpu-eval-jobs/e-u1/cancel"))

    assert reply.status_code == 200
    assert reply.json()["job_id"] == "e-u1"
    assert ("mark_cancellation_requested" in [c[0] for c in gpu_app.state.calls]) == (action == "cancel")


@pytest.mark.parametrize("action", ["status", "cancel"])
@pytest.mark.parametrize("job_id, code", [("gone", 404), ("v-u1", 400)], ids=["missing", "not-an-evaluation"])
def test_status_and_cancel_answer_a_missing_job_or_another_type_as_before(gpu_app, action, job_id, code):
    gpu_app.state.jobs.update(EVALS)
    gpu_app.caller["user"] = {"uid": "u1"}
    reply = (gpu_app.client.get(f"/gpu-eval-jobs/{job_id}/status") if action == "status"
             else gpu_app.client.post(f"/gpu-eval-jobs/{job_id}/cancel"))

    assert reply.status_code == code
    assert "mark_cancellation_requested" not in [c[0] for c in gpu_app.state.calls]



# ------------------------------------------------------------------------------------------------ close-out P0C-R-M1
# Phase 0 close-out fix pass (independent review P0C-R-M1): the survivors of the function-scoped mutation campaigns over
# the functions P0-4j and P0-4k changed (`mutation/jk-*`, scope base 8f634fdb9). Each test names the survivors it kills.


def test_the_spend_check_names_no_refusal_when_it_lets_a_job_through():
    """Kills credit_limit L120 / L130 (``None`` -> ``''``): an allowed decision, an admin's or a fitting balance, carries
    no refusal code."""
    assert credit_limit.check({"granted_usd": 0.0}, True, 5.0).code is None
    assert credit_limit.check({"granted_usd": 5.0, "total_used_usd": 0.0}, False, 0.1).code is None


@pytest.mark.parametrize("short_by, allowed", [(4e-7, True), (6e-7, False)])
def test_the_spend_check_forgives_float_noise_to_six_decimals_only(short_by, allowed):
    """Kills credit_limit L128 (``round(margin, 6)`` -> ``7``): a shortfall below half a millionth of a dollar is float
    noise and fits; one above it is refused."""
    decision = credit_limit.check({"granted_usd": 1.0, "total_used_usd": 0.0}, False, 1.0 + short_by)
    assert decision.allowed is allowed


def test_the_credit_service_says_why_it_refuses_a_cost_or_a_grant():
    """Kills services/credits L282 and L394 (the refusal texts)."""
    service = CreditsService.__new__(CreditsService)
    service.db = MagicMock()

    with pytest.raises(ValueError, match=r"^a booked cost must be a finite, non-negative number$"):
        anyio.run(lambda: service.record_credit(user_id="u1", project_id="solo", job_id="j", job_type="t",
                                                provider_id="gemini", cost_usd=-1.0, update_job_doc=False))
    with pytest.raises(ValueError, match=r"^a grant must be a finite, non-zero number$"):
        anyio.run(lambda: service.grant("u2", 0, "", "a1"))


def test_the_record_route_takes_explicit_zero_counts():
    """Kills credits L33 / L34 / L36 (``ge=0`` -> ``ge=1``): a call that reports zero tokens of a kind is valid."""
    body = credits_routes.RecordCreditRequest(job_type="bg_analyze", input_tokens=0, output_tokens=0, thinking_tokens=0)
    assert (body.input_tokens, body.output_tokens, body.thinking_tokens) == (0, 0, 0)


def test_the_record_route_books_a_direct_call_as_gemini_with_no_job_doc_when_no_provider_is_named(record_app):
    """Kills credits L38 (default ``'gemini'``), L341 (``'direct-'``) and L345 (``update_job_doc=False``)."""
    reply = _record(record_app)

    assert reply.status_code == 200
    [(_, booked)] = record_app.state.calls
    assert booked["provider_id"] == "gemini"
    assert booked["job_id"].startswith("direct-") and len(booked["job_id"]) == len("direct-") + 36
    assert booked["update_job_doc"] is False


def test_the_routers_keep_their_tags():
    """Kills credits L16 and gpu_eval_jobs L59 (the routers' OpenAPI tags)."""
    assert credits_routes.router.tags == ["credits"]
    assert gpu_eval_jobs.router.tags == ["gpu-eval-jobs"]


@pytest.fixture
def usage_app(store, monkeypatch):
    """The usage routes with a service that records what each was asked and answers rows with 7-decimal costs."""
    asked = []
    rows = [{"total_usd": 0.1234564, "cost_usd": 0.1234564, "provider_id": "gemini", "job_type": "t"}] * 2

    def method(name, answer):
        async def call(*args, **kwargs):
            asked.append((name, args, kwargs))
            return answer
        return call

    service = SimpleNamespace(
        get_provider_breakdown=method("providers", rows), get_stage_breakdown=method("stages", rows),
        get_project_breakdown=method("projects", rows), get_usage_breakdown=method("usage", rows),
        get_all_summary=method("summary", {"ok": 1}), get_dashboard=method("dashboard", {"ok": 1}),
        get_user_summary=method("me", {"ok": 1}), get_project_usage=method("project", rows),
    )
    monkeypatch.setattr(credits_routes, "get_credits_service", lambda: service)
    app = _client(credits_routes.router, store)
    app.caller["user"] = {"uid": "a1"}
    app.asked = asked
    return app


ADMIN_USAGE = [
    ("/credits/usage/providers", "providers", {"user_id", "project_id", "start_date", "end_date"}),
    ("/credits/usage/stages", "stages", {"user_id", "project_id", "start_date", "end_date"}),
    ("/credits/usage/projects", "projects", {"user_id", "project_id", "start_date", "end_date"}),
    ("/credits/usage/summary", "summary", {"user_id", "project_id", "start_date", "end_date"}),
    ("/credits/usage/dashboard", "dashboard", {"user_id", "project_id", "start_date", "end_date"}),
    ("/credits/usage", "usage", {"user_id", "provider_id", "job_type", "start_date", "end_date"}),
]


@pytest.mark.parametrize("path, name, filters", ADMIN_USAGE, ids=[p for p, _, _ in ADMIN_USAGE])
def test_an_admin_usage_route_with_no_filter_asks_the_service_for_everything(usage_app, path, name, filters):
    """Kills the ``None`` -> ``''`` defaults of the six cross-user usage routes (credits L212-L300): with no query
    parameter every filter reaches the service as ``None``, never as an empty value."""
    reply = usage_app.client.get(path)

    assert reply.status_code == 200
    [(asked, _, kwargs)] = [a for a in usage_app.asked if a[0] == name]
    assert {k: kwargs[k] for k in filters} == dict.fromkeys(filters)
    if name == "usage":
        assert kwargs["limit"] == 100


@pytest.mark.parametrize("limit, code", [(500, 200), (501, 422)])
def test_the_usage_route_lists_at_most_500_rows(usage_app, limit, code):
    """Kills credits L301 (``limit`` default 100 and bound 500)."""
    assert usage_app.client.get(f"/credits/usage?limit={limit}").status_code == code


@pytest.mark.parametrize("path, key", [("/credits/usage/providers", "providers"), ("/credits/usage/stages", "stages"),
                                       ("/credits/usage/projects", "projects")])
def test_an_admin_breakdown_answers_its_rows_and_a_total_to_six_decimals(usage_app, path, key):
    """Kills credits L237-L238, L257-L258, L274-L275 (the answer's keys, the summed field and the rounding)."""
    reply = usage_app.client.get(path)

    assert set(reply.json()) == {key, "total_usd"}
    assert len(reply.json()[key]) == 2
    assert reply.json()["total_usd"] == 0.246913


def test_the_admin_usage_list_answers_its_rows_count_and_total_to_six_decimals(usage_app):
    """Kills credits L313-L317."""
    body = usage_app.client.get("/credits/usage").json()

    assert set(body) == {"total_used_usd", "transaction_count", "transactions"}
    assert (body["total_used_usd"], body["transaction_count"], len(body["transactions"])) == (0.246913, 2, 2)


ME_ROUTES = [("/credits/me", "me", {"start_date", "end_date"}),
             ("/credits/project/solo", "project", {"start_date", "end_date"}),
             ("/credits/project/solo/stages", "stages", {"start_date", "end_date"}),
             ("/credits/me/stages", "stages", {"project_id", "start_date", "end_date"}),
             ("/credits/me/providers", "providers", {"project_id", "start_date", "end_date"}),
             ("/credits/me/projects", "projects", {"project_id", "start_date", "end_date"}),
             ("/credits/me/dashboard", "dashboard", {"project_id", "start_date", "end_date"})]


@pytest.mark.parametrize("path, name, filters", ME_ROUTES, ids=[p for p, _, _ in ME_ROUTES])
def test_a_callers_own_usage_route_with_no_filter_asks_for_everything(usage_app, path, name, filters):
    """Kills the ``None`` -> ``''`` defaults of the caller's own usage routes (credits L77-L198; their defaults are
    module-level code, so in the diff scope): with no query parameter every filter reaches the service as ``None``."""
    reply = usage_app.client.get(path)

    assert reply.status_code == 200
    [(_, _, kwargs)] = [a for a in usage_app.asked if a[0] == name]
    assert {k: kwargs[k] for k in filters if k in kwargs} == {k: None for k in filters if k in kwargs}
    assert filters & set(kwargs)


class _Ledger:
    """A Firestore double for ``record_credit`` and ``grant``: every write recorded with its path and options."""

    def __init__(self, user_doc=None, transaction_fails=False):
        self.writes, self.user_doc, self.transaction_fails = [], user_doc, transaction_fails

    def collection(self, name):
        return _Ref(self, (name,))

    def transaction(self):
        if self.transaction_fails:
            raise RuntimeError("no transaction")
        return SimpleNamespace(set=lambda ref, data, merge=False: self.writes.append(("txn", ref.path, data, merge)))

    def batch(self):
        async def commit():
            return None
        return SimpleNamespace(set=lambda ref, data, merge=False: self.writes.append(("batch", ref.path, data, merge)),
                               commit=commit)


class _Ref:
    def __init__(self, ledger, path):
        self.ledger, self.path = ledger, path

    def document(self, name):
        return _Ref(self.ledger, (*self.path, name))

    def collection(self, name):
        return _Ref(self.ledger, (*self.path, name))

    async def get(self, transaction=None):
        doc = self.ledger.user_doc
        return SimpleNamespace(exists=doc is not None, to_dict=lambda: dict(doc or {}))

    async def update(self, data):
        self.ledger.writes.append(("update", self.path, data, False))

    async def create(self, data):
        # 12-17 (cost ledger): record_credit writes its cost_ledger record create-if-absent first.
        self.ledger.writes.append(("create", self.path, data, False))


@pytest.fixture
def ledger(monkeypatch):
    import app.services.credits as credits

    monkeypatch.setattr(credits.firestore, "async_transactional", lambda fn: fn)
    monkeypatch.setattr(credits.uuid, "uuid4", lambda: "id-1")

    def make(**kwargs):
        service = CreditsService.__new__(CreditsService)
        service.db = _Ledger(**kwargs)
        return service
    return make


def _book(service, **overrides):
    args = dict(user_id="u1", project_id="solo", job_id="j1", job_type="rc3_frame", provider_id="gemini",
                cost_usd=0.25, update_job_doc=True)
    anyio.run(lambda: service.record_credit(**{**args, **overrides}))
    return service.db.writes


def _inc(value):
    from google.cloud import firestore

    return firestore.Increment(value)


def _row_and_totals(writes, how):
    by_path = {w[1]: w for w in writes if w[0] == how}
    return (by_path[("credit_transactions", "id-1")], by_path[("user_credits", "u1")],
            by_path[("user_credits", "u1", "projects", "solo")])


@pytest.mark.parametrize("how", ["txn", "batch"])
def test_a_booking_writes_its_row_the_users_total_and_the_projects_counter(ledger, how, caplog):
    """Kills services/credits L287-L312, L301, L340-L342 and L361-L362 (the ledger row's fields, the user and project
    totals, their merge flag, the project path, the fallback warning): the writes the balance is computed from."""
    service = ledger(user_doc={"granted_usd": 1.0, "total_used_usd": 0.5}, transaction_fails=how == "batch")
    with caplog.at_level("WARNING", logger="app.services.credits"):
        writes = _book(service)

    row, user, project = _row_and_totals(writes, how)
    expected_row = {"id": "id-1", "user_id": "u1", "project_id": "solo", "job_id": "j1", "job_type": "rc3_frame",
                    "provider_id": "gemini", "cost_usd": 0.25}
    assert {k: row[2][k] for k in expected_row} == expected_row and "created_at" in row[2]
    assert row[3] is False
    assert user[2] == {"user_id": "u1", "total_used_usd": _inc(0.25), "transaction_count": _inc(1),
                       "last_updated": row[2]["created_at"]}
    assert project[2] == {"project_id": "solo", "used_usd": _inc(0.25), "transaction_count": _inc(1),
                          "last_updated": row[2]["created_at"]}
    assert user[3] is True and project[3] is True
    if how == "txn":
        assert row[2]["used_after_usd"] == 0.75 and row[2]["balance_after_usd"] == 0.25
    else:
        assert [r.getMessage() for r in caplog.records] == [
            "[CREDITS] balance transaction failed, falling back to batch (user=u1 job=j1): no transaction"]
    [(_, path, record, _)] = [w for w in writes if w[0] == "create"]
    assert path == ("cost_ledger", "credit-id-1") and record["credit_transaction_id"] == "id-1"
    assert row[2]["operation_id"] == "credit-id-1" and record["booked_usd"] == 0.25


def test_a_booking_counts_in_the_global_stats_by_provider_and_stage(ledger):
    """Kills services/credits L347-L353 and L363 (the global stats' fields, keys and merge flag)."""
    writes = _book(ledger(user_doc={}))

    [stats] = [w for w in writes if w[1] == ("credit_stats", "global_stats")]
    assert stats[2] == {
        "total_used_usd": _inc(0.25), "transaction_count": _inc(1),
        "providers.gemini.total_usd": _inc(0.25), "providers.gemini.call_count": _inc(1),
        "stages.rc3_frame.total_usd": _inc(0.25), "stages.rc3_frame.call_count": _inc(1),
        "last_updated": stats[2]["last_updated"],
    }
    assert stats[0] == "batch" and stats[3] is True


@pytest.mark.parametrize("update_job_doc", [True, False])
def test_a_booking_adds_its_cost_to_the_job_only_when_asked(ledger, update_job_doc, caplog):
    """Kills services/credits L367-L373 (the job doc's cost, and the debug line naming the booking)."""
    with caplog.at_level("DEBUG", logger="app.services.credits"):
        writes = _book(ledger(user_doc={}), update_job_doc=update_job_doc)

    updates = [w for w in writes if w[0] == "update"]
    assert updates == ([("update", ("job_queue", "j1"), {"cost_usd": _inc(0.25)}, False)] if update_job_doc else [])
    assert "Recorded credit: user=u1 job=j1 type=rc3_frame provider=gemini cost=$0.2500" in [
        r.getMessage() for r in caplog.records]


def test_a_grant_writes_its_row(ledger):
    """Kills services/credits L400-L405 (the grant row's fields)."""
    service = ledger(user_doc={"first_grant_at": "x"})
    row = anyio.run(lambda: service.grant("u2", 5.0, "note", "a1"))

    assert {k: row[k] for k in ("id", "user_id", "amount_usd", "note", "granted_by")} == {
        "id": "id-1", "user_id": "u2", "amount_usd": 5.0, "note": "note", "granted_by": "a1"}
    assert "created_at" in row
    assert ("txn", ("credit_grants", "id-1"), row, False) in service.db.writes


def test_the_intent_evaluation_says_why_a_payload_is_refused(gpu_app):
    """Kills gpu_eval_jobs L127 (the message of a payload JSON cannot carry)."""
    gpu_app.caller["user"] = {"uid": "a1"}
    raw = '{"project_id": "solo", "source_job_id": "render", "evaluator": "noop", "payload": {"score": NaN}}'
    reply = gpu_app.client.post("/gpu-eval-jobs/submit", content=raw, headers={"content-type": "application/json"})

    assert reply.json() == _invalid("The payload is too large or malformed")


@pytest.mark.parametrize("payload", [{"shots": {"not": "a list"}}, {"shots": [{}] * 201}],
                         ids=["shots-not-list", "too-many-shots"])
def test_the_identity_evaluation_says_why_a_payload_is_refused(gpu_app, payload):
    """Kills gpu_eval_jobs L141 and L143 (the messages of a malformed or oversized identity payload)."""
    reply = _evaluate(gpu_app, evaluator="identity", payload=payload)

    assert reply.json() == _invalid("The payload is too large or malformed")


def test_a_noop_evaluation_keeps_its_payload_as_given(gpu_app):
    """Kills gpu_eval_jobs L138 (``elif evaluator == 'identity'`` -> ``True``): only the identity evaluation gets its
    frame addresses rebuilt; a noop payload is stored as sent."""
    reply = _evaluate(gpu_app, evaluator="noop", payload={"score": 1})

    assert reply.status_code == 200
    assert gpu_app.state.created.payload == {"score": 1}


def test_a_duplicate_evaluation_is_answered_with_the_existing_job(gpu_app, monkeypatch):
    """Kills gpu_eval_jobs L183-L190 (the 409's message, evaluator and hint)."""
    from app.services.firestore import DuplicateGpuEvalJob

    async def duplicate(request, user_id):
        raise DuplicateGpuEvalJob("render", "intent", [("old", "completed")])

    monkeypatch.setattr(gpu_eval_jobs.get_job_queue_service(), "create_gpu_eval_job", duplicate)
    reply = _evaluate(gpu_app)

    assert reply.status_code == 409
    detail = reply.json()["detail"]
    assert detail["message"] == str(DuplicateGpuEvalJob("render", "intent", [("old", "completed")]))
    assert (detail["source_job_id"], detail["evaluator"]) == ("render", "intent")
    assert detail["existing_jobs"] == [{"job_id": "old", "status": "completed"}]
    assert detail["hint"] == "set replace_existing to re-evaluate; the prior verdict is archived"


def test_the_worker_says_it_discarded_a_verdict_reviewed_meanwhile(worker, monkeypatch, caplog):
    """Kills gpu_eval_generation L373 (the log line of a verdict discarded because a review landed)."""
    queue = worker.use(_Queue(_eval_job()))

    async def evaluator(payload):
        queue.reviews[("render", "noop")] = {"decision": "agree"}
        return {"verdict": "not_applicable", "reason": "test", "model": None, "details": {}}

    monkeypatch.setitem(gpu_eval_generation.EVALUATORS, "noop", evaluator)
    with caplog.at_level("INFO", logger=gpu_eval_generation.logger.name):
        anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    assert "[GPU-EVAL] job e1: source job render was reviewed meanwhile; verdict discarded" in [
        r.getMessage() for r in caplog.records]


def test_the_worker_writes_the_whole_verdict_to_the_source_job_and_to_its_own(worker, monkeypatch):
    """Kills gpu_eval_generation L362-L368 (the verdict's fields) and L350 (an empty payload is ``{}``)."""
    job = _eval_job()
    job.gpu_eval_payload = None
    queue = worker.use(_Queue(job))

    async def evaluator(payload):
        worker.ran.append(payload)
        return {"verdict": "not_applicable", "reason": "test", "model": "m-1", "details": {"k": 1}}

    monkeypatch.setitem(gpu_eval_generation.EVALUATORS, "noop", evaluator)
    result = anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    verdict = queue.verdicts[("render", "noop")]
    assert {k: verdict[k] for k in ("gate", "sampled", "verdict", "reason", "model", "details", "source",
                                    "gpu_eval_job_id")} == {
        "gate": "noop", "sampled": True, "verdict": "not_applicable", "reason": "test", "model": "m-1",
        "details": {"k": 1},
        "source": "gpu_eval", "gpu_eval_job_id": "e1"}
    assert "evaluated_at" in verdict
    assert worker.ran == [{}]
    assert result == {"evaluator": "noop", "source_job_id": "render", "verdict": verdict}


def test_the_worker_writes_no_source_verdict_for_a_job_without_a_source(worker):
    """Kills gpu_eval_generation L376 (``if source_job_id`` -> ``True``)."""
    job = _eval_job()
    job.gpu_eval_source_job_id = None
    queue = worker.use(_Queue(job))
    anyio.run(gpu_eval_generation.process_gpu_eval, "e1")

    assert queue.verdicts == {}
    assert queue.updates[-1][1]["verdict"]["gate"] == "noop"

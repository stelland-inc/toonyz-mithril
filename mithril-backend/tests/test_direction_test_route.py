"""#1165: direction test submit route."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import rc3_spend
from app.api.deps import CurrentUser, get_current_user
from app.api.routes import direction_test as route
from app.models.job import JobStatus

BODY = {"start_image_url": "https://x/s.png", "prompt": "  A walks in  ", "duration": 5, "aspect_ratio": "16:9"}


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="u1")
    return TestClient(app)


@pytest.fixture
def jobs():
    service = MagicMock()
    service.create_job = AsyncMock(
        return_value=SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))
    )
    task = MagicMock()
    task.kiq = AsyncMock()
    with patch.object(route, "get_job_queue_service", return_value=service), patch.object(
        route, "process_video_job", task
    ), patch.object(rc3_spend, "committed_usd", AsyncMock(return_value=0.0)):
        service.task = task
        yield service


def _gate(enabled: bool, doc: dict | None = None, admin: bool = False):
    svc = MagicMock()
    svc.is_admin = AsyncMock(return_value=admin)
    svc.get_user_summary = AsyncMock(return_value=doc or {})
    return (
        patch.object(rc3_spend, "get_settings", return_value=SimpleNamespace(credit_limit_enabled=enabled)),
        patch.object(rc3_spend, "get_credits_service", return_value=svc),
    )


def test_creates_one_fixed_job_and_queues_it(client, jobs):
    a, b = _gate(False)
    with a, b:
        res = client.post("/direction-test/submit", json={**BODY, "reference_image_urls": ["r1", "r2"],
                                                          "project_id": "evil", "provider_id": "sora"})
    assert res.status_code == 200 and res.json()["job_id"] == "job-1"
    request, user_id = jobs.create_job.await_args.args
    assert user_id == "u1"
    assert request.project_id == "direction-test" and request.provider_id == "seedance"
    assert request.generate_audio is True
    assert request.image_url == "https://x/s.png" and request.reference_image_urls == ["r1", "r2"]
    assert request.prompt == "A walks in" and request.duration == 5 and request.aspect_ratio == "16:9"
    jobs.task.kiq.assert_awaited_once_with("job-1", None)


@pytest.mark.parametrize(
    "patch_body",
    [
        {"start_image_url": ""},
        {"prompt": "   "},
        {"prompt": "x" * 4001},
        {"reference_image_urls": ["r"] * 9},
        {"duration": 12},
        {"aspect_ratio": "1:1"},
    ],
)
def test_bad_input_is_422(client, jobs, patch_body):
    res = client.post("/direction-test/submit", json={**BODY, **patch_body})
    assert res.status_code == 422
    jobs.create_job.assert_not_called()


def test_missing_start_image_is_422(client, jobs):
    body = {k: v for k, v in BODY.items() if k != "start_image_url"}
    assert client.post("/direction-test/submit", json=body).status_code == 422


def test_low_balance_is_402_and_no_job(client, jobs):
    a, b = _gate(True, {"granted_usd": 0.01})
    with a, b:
        res = client.post("/direction-test/submit", json=BODY)
    assert res.status_code == 402
    assert res.json()["detail"]["code"] == "balance_too_low"
    jobs.create_job.assert_not_called()
    jobs.task.kiq.assert_not_called()


def test_admin_is_never_refused(client, jobs):
    a, b = _gate(True, None, admin=True)
    with a, b:
        assert client.post("/direction-test/submit", json=BODY).status_code == 200


def test_gate_off_reads_nothing(client, jobs):
    a, b = _gate(False)
    with a, patch.object(rc3_spend, "get_credits_service") as svc_factory:
        assert client.post("/direction-test/submit", json=BODY).status_code == 200
    svc_factory.assert_not_called()


def test_enough_balance_passes(client, jobs):
    a, b = _gate(True, {"granted_usd": 5.0})
    with a, b:
        assert client.post("/direction-test/submit", json=BODY).status_code == 200


def test_model_limits_match_the_constants():
    from app.core import direction_test
    from app.models.job import DirectionTestSubmitRequest

    props = DirectionTestSubmitRequest.model_json_schema()["properties"]
    assert props["reference_image_urls"]["maxItems"] == direction_test.MAX_REFERENCES
    assert props["prompt"]["maxLength"] == direction_test.MAX_PROMPT_CHARS
    assert tuple(props["duration"]["enum"]) == direction_test.DURATIONS

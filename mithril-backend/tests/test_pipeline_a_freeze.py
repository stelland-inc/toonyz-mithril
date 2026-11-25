"""Audit P3.3: Pipeline A frozen behind PIPELINE_A_FROZEN (default off)."""

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.api import pipeline_a
from app.services import firestore

TYPES = {"pa": "webnovel-trailer", "rc3": "webnovel-trailer-rc3", "manga": "manga-to-video"}


def test_the_request_names_its_projects_top_level_or_in_a_batch():
    assert pipeline_a.project_ids({"project_id": "a", "projectId": "a"}) == ["a"]
    assert pipeline_a.project_ids({"jobs": [{"project_id": "b"}, {"projectId": "c"}, "x"]}) == ["b", "c"]
    assert pipeline_a.project_ids(["not", "a", "dict"]) == []


def test_only_writes_to_pipeline_a_projects_are_refused():
    assert pipeline_a.refuses("POST", "/api/v1/jobs/submit", ["webnovel-trailer"])
    assert not pipeline_a.refuses("POST", "/api/v1/jobs/submit", ["webnovel-trailer-rc3", "manga-to-video", None])
    assert not pipeline_a.refuses("GET", "/api/v1/jobs/x", ["text-to-video"])
    assert not pipeline_a.refuses("POST", "/api/v1/jobs/j1/cancel", ["text-to-video"])


@pytest.fixture
def client(monkeypatch):
    class Runs:
        async def get_project(self, project_id):
            return {"projectType": TYPES[project_id]} if project_id in TYPES else None

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    router = APIRouter()

    @router.post("/submit")
    async def submit(body: dict):
        return {"got": body}

    @router.post("/{job_id}/cancel")
    async def cancel(job_id: str, body: dict):
        return {"cancelled": job_id}

    app = FastAPI()
    app.include_router(router, prefix="/api/v1/jobs", dependencies=[Depends(pipeline_a.pipeline_a_guard)])
    return TestClient(app)


def test_the_guard_refuses_a_frozen_projects_generation_and_passes_the_rest(client, monkeypatch):
    settings = pipeline_a.get_settings()
    monkeypatch.setattr(settings, "pipeline_a_frozen", False)
    assert client.post("/api/v1/jobs/submit", json={"project_id": "pa"}).status_code == 200
    monkeypatch.setattr(settings, "pipeline_a_frozen", True)
    refused = client.post("/api/v1/jobs/submit", json={"project_id": "pa"})
    assert refused.status_code == 423 and refused.json()["detail"]["code"] == "pipeline_a_frozen"
    for project in ("rc3", "manga", "unknown"):
        ok = client.post("/api/v1/jobs/submit", json={"project_id": project})
        assert ok.status_code == 200 and ok.json()["got"] == {"project_id": project}  # the body still arrives
    assert client.post("/api/v1/jobs/j1/cancel", json={"project_id": "pa"}).status_code == 200
    assert client.post("/api/v1/jobs/submit", json={"jobs": [{"project_id": "rc3"}, {"project_id": "pa"}]}).status_code == 423


def test_the_freeze_is_in_no_quality_profile():
    from app.core.rc3_profiles import PROFILES

    assert all("pipeline_a_frozen" not in profile for profile in PROFILES.values())
    assert type(pipeline_a.get_settings()).model_fields["pipeline_a_frozen"].default is False

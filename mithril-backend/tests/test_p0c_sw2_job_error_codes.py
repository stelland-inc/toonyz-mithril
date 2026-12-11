"""Phase 0 P0C-SW-2, review P0CSW2-R-M1 (and R-I2): every code the app stores on a job reads back through the status API.

The RC3 job status routes and ``GET /jobs/project/{id}`` build ``JobError(code=job.error_code)``, whose ``code`` is
``app.models.job.ErrorCode``. A stored code outside the enum made them answer 500: the job check's ``series_forbidden``
(this slice), the direction route's ``step3_gate`` (R-I2, earlier), and others found by the sweep below
(``lost_worker``, ``glossary_unavailable``, ``source_text_unavailable``, ``queue_failed``, and the worker codes of
``app.core.errors.ErrorCode``). Now each is a member, and a static sweep keeps every stored code one. Offline: the job
queue is a stand-in returning a real ``JobDocument``."""

from __future__ import annotations

import ast
import pathlib
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import (
    jobs,
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_direction_jobs,
    rc3_frame_jobs,
    rc3_music_jobs,
    rc3_script_jobs,
    rc3_semantic_review_jobs,
    rc3_storyboard_jobs,
    rc3_video_request_jobs,
)
from app.models import job as models
from app.models.job import ErrorCode, JobError
from app.workers import rc3_job_access

APP = pathlib.Path(__file__).resolve().parent.parent / "app"
ROUTERS = {
    "script": (rc3_script_jobs, "RC3_SCRIPT"),
    "direction": (rc3_direction_jobs, "RC3_DIRECTION"),
    "storyboard": (rc3_storyboard_jobs, "RC3_STORYBOARD"),
    "frame": (rc3_frame_jobs, "RC3_FRAME"),
    "video_request": (rc3_video_request_jobs, "RC3_VIDEO_REQUEST"),
    "clip": (rc3_clip_jobs, "RC3_CLIP"),
    "cut": (rc3_cut_jobs, "RC3_CUT"),
    "music": (rc3_music_jobs, "RC3_MUSIC"),
    "semantic_review": (rc3_semantic_review_jobs, "RC3_SEMANTIC_REVIEW"),
}
STEP3_TEXT = "The Step 3 records changed, so this direction was not written"


def _job(kind: str, code: str, message: str, job_id: str = "j1") -> models.JobDocument:
    now = datetime.now(UTC)
    return models.JobDocument(
        id=job_id, type=getattr(models.JobType, kind), project_id="p1", scene_index=0, clip_index=0, provider_id="x",
        prompt="", aspect_ratio="", status=models.JobStatus.FAILED, created_at=now, updated_at=now, user_id="u1",
        error_code=code, error_message=message, error_retryable=False, rc3_run_id="r", rc3_direction_id="d",
        rc3_storyboard_id="s", rc3_plan_id="pl", rc3_shot_id="sh",
    )


def _client(router) -> TestClient:
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1", role=None)
    return TestClient(application, raise_server_exceptions=False)


def _status(monkeypatch, name, job):
    module, _ = ROUTERS[name]

    async def get_job(job_id):
        return job if job_id == job.id else None

    monkeypatch.setattr(module, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))
    return _client(module.router).get("/" + module.router.prefix.strip("/") + f"/{job.id}/status")


# --- through the status routes ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(ROUTERS))
def test_a_series_refused_job_reads_back_with_its_code_and_plain_text_on_every_rc3_status_route(monkeypatch, name):
    job = _job(ROUTERS[name][1], rc3_job_access.SERIES_REFUSED_CODE, rc3_job_access.SERIES_REFUSED)
    response = _status(monkeypatch, name, job)
    assert response.status_code == 200, response.text
    assert response.json()["error"] == {"code": "series_forbidden", "message": rc3_job_access.SERIES_REFUSED,
                                        "retryable": False, "retry_after": None}


def test_a_step3_gate_direction_reads_back_with_its_code_and_text(monkeypatch):
    job = _job("RC3_DIRECTION", "step3_gate", STEP3_TEXT)
    response = _status(monkeypatch, "direction", job)
    assert response.status_code == 200, response.text
    assert (response.json()["error"]["code"], response.json()["error"]["message"]) == ("step3_gate", STEP3_TEXT)


@pytest.mark.parametrize("code", [c.value for c in ErrorCode])
def test_every_member_reads_back_through_a_status_route(monkeypatch, code):
    response = _status(monkeypatch, "frame", _job("RC3_FRAME", code, "m"))
    assert response.status_code == 200, response.text
    assert response.json()["error"]["code"] == code


def test_the_project_job_list_reads_back_refused_jobs(monkeypatch):
    listed = [_job("RC3_FRAME", rc3_job_access.SERIES_REFUSED_CODE, rc3_job_access.SERIES_REFUSED, "j1"),
              _job("RC3_DIRECTION", "step3_gate", STEP3_TEXT, "j2"),
              _job("RC3_SCRIPT", "invalid_request", rc3_job_access.REFUSED, "j3")]

    async def get_project_jobs(**kwargs):
        return listed

    monkeypatch.setattr(jobs, "get_job_queue_service", lambda: SimpleNamespace(get_project_jobs=get_project_jobs))
    response = _client(jobs.router).get("/" + jobs.router.prefix.strip("/") + "/project/p1")
    assert response.status_code == 200, response.text
    assert [(j["job_id"], j["error"]["code"], j["error"]["message"]) for j in response.json()] == [
        ("j1", "series_forbidden", rc3_job_access.SERIES_REFUSED),
        ("j2", "step3_gate", STEP3_TEXT),
        ("j3", "invalid_request", rc3_job_access.REFUSED),
    ]


def test_the_refusal_code_stays_a_plain_string_for_the_job_the_stage_document_and_the_task():
    assert type(rc3_job_access.SERIES_REFUSED_CODE) is str
    assert rc3_job_access.SERIES_REFUSED_CODE == ErrorCode.SERIES_FORBIDDEN.value == "series_forbidden"
    assert JobError(code=rc3_job_access.SERIES_REFUSED_CODE, message="m").code is ErrorCode.SERIES_FORBIDDEN


# --- every stored code is a member --------------------------------------------------------------------------------------


def _stored_literals() -> dict[str, list[str]]:
    """String constants the app stores as a job's ``error_code``: the code argument of ``fail_job``, of the handlers'
    ``fail`` / ``_fail`` wrappers and of ``*FailedError``, an ``error_code=`` / ``final_error_code=`` keyword, and an
    ``"error_code"`` dict entry."""
    found: dict[str, list[str]] = {}

    def add(node, where):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.setdefault(node.value, []).append(where)

    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            where = f"{path.relative_to(APP)}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None) or ""
                if name == "fail_job" and len(node.args) > 1:
                    add(node.args[1], where)
                if name == "fail" and node.args:
                    add(node.args[0], where)
                if name == "_fail" and len(node.args) > 3:
                    add(node.args[3], where)
                if name.endswith("FailedError") and node.args:
                    add(node.args[0], where)
                for keyword in node.keywords:
                    if keyword.arg in ("error_code", "final_error_code"):
                        add(keyword.value, where)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value == "error_code":
                        add(value, where)
    return found


def test_every_code_the_app_stores_on_a_job_is_a_member():
    members = {c.value for c in ErrorCode}
    literals = _stored_literals()
    assert {"step3_gate", "lost_worker", "glossary_unavailable", "queue_failed"} <= set(literals)  # the sweep sees them
    assert {code: where for code, where in literals.items() if code not in members} == {}


def test_the_worker_error_codes_and_the_named_job_codes_are_members():
    from app.core.errors import ErrorCode as WorkerErrorCode
    from app.runtime import errors as runtime_errors
    from app.workers.handlers import rc3_clip_generation as clip

    members = {c.value for c in ErrorCode}
    assert {c.value for c in WorkerErrorCode} <= members  # stored as ``error.code.value``
    assert {rc3_job_access.SERIES_REFUSED_CODE, runtime_errors.STATE_UNAVAILABLE} <= members
    stops = [value for name, value in vars(clip).items() if name.isupper() and isinstance(value, str)]
    assert {clip._job_error_code(code) for code in stops} <= members  # the clip's stop codes, as the job stores them


def test_the_sweep_catches_a_code_outside_the_enum(tmp_path, monkeypatch):
    """The sweep itself, on a synthetic module: a new literal code is reported."""
    module = tmp_path / "app"
    module.mkdir()
    (module / "x.py").write_text("async def f(q):\n    await q.fail_job('j', 'brand_new_code', 'm')\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "APP", module)
    assert "brand_new_code" in _stored_literals()

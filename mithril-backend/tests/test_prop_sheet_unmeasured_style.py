"""PV1-D1 (PV-1, 2026-12-06): a sheet drawn on a project with no style profile has a style score of ``None`` ("not
measured", audit P2.3). The job completes, and nothing after that may raise: before the fix, the final log line formatted
``None`` with ``:.2f``, the error handler then tried completed -> failed, and every such draw ended as an error after
its sheet was saved."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.style_scorer import StyleScore, not_measured
from app.workers.handlers import prop_design_sheet_generation as handler


@pytest.fixture
def pipeline(monkeypatch):
    job = MagicMock(id="job-1", project_id="p1", prop_id="prop-1", prop_name="C_A", prop_category="character",
                    prompt="SHEET PROMPT", reference_urls=[], aspect_ratio="16:9", status="pending", type="prop_design_sheet",
                    style_retry_count=0, max_style_retries=2, style_attempt=0)
    queue = MagicMock(get_job=AsyncMock(return_value=job), update_job=AsyncMock(), update_job_status=AsyncMock())
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_prop_design_sheet_service",
                        lambda: MagicMock(update_prop_design_sheet=AsyncMock()))
    monkeypatch.setattr(handler, "bind_job_context", lambda _job: None)
    monkeypatch.setattr(handler, "check_cancellation", AsyncMock())
    monkeypatch.setattr(handler, "_get_api_key", lambda *_a, **_k: "key")
    monkeypatch.setattr(handler, "_stage_prepare", AsyncMock(return_value=([], [], [], [], None)))
    monkeypatch.setattr(handler, "_stage_generate", AsyncMock(return_value=b"png"))
    monkeypatch.setattr(handler, "_stage_upload", AsyncMock(return_value={"image_url": "https://cdn/s.png",
                                                                          "s3_file_name": "props/s.png"}))
    monkeypatch.setattr(handler, "_stage_complete", AsyncMock())
    monkeypatch.setattr(handler, "_stage_head_crop", AsyncMock(return_value=(None, "disabled")))
    handle_error = AsyncMock(return_value={"status": "error"})
    monkeypatch.setattr(handler, "_handle_error", handle_error)
    return handle_error


@pytest.mark.asyncio
@pytest.mark.parametrize("score", [not_measured("no style profile", honest=True), StyleScore(0.87, True, "ok", "")])
async def test_a_completed_sheet_ends_completed_whatever_its_style_score(monkeypatch, pipeline, score):
    monkeypatch.setattr(handler, "_stage_score", AsyncMock(return_value=score))
    result = await handler.process_prop_design_sheet_generation("job-1", "worker-1")
    assert result["status"] == "completed"
    pipeline.assert_not_awaited()


def test_the_score_text_says_not_measured_for_none_and_two_decimals_otherwise():
    assert handler._score_text(not_measured("no style profile", honest=True)) == "not measured"
    assert handler._score_text(StyleScore(0.866, True, "ok", "")) == "0.87"


@pytest.mark.asyncio
@pytest.mark.parametrize("server_key, flow", [("key", "text_to_video"), ("servers", None)])
async def test_a_sheet_on_the_users_own_key_leaves_the_flow_and_stays_on_gemini(monkeypatch, pipeline, server_key, flow):
    """#1200 D7: the pipeline fixture's key is "key"; it is the user's own when the server has another."""
    monkeypatch.setattr(handler.settings, "gemini_api_key", server_key)
    monkeypatch.setattr(handler, "_stage_score", AsyncMock(return_value=StyleScore(0.87, True, "ok", "")))
    job = await handler.get_job_queue_service().get_job("job-1")
    job.draw_flow = "text_to_video"
    await handler.process_prop_design_sheet_generation("job-1", "worker-1")
    assert handler._stage_generate.await_args.args[0].draw_flow == flow

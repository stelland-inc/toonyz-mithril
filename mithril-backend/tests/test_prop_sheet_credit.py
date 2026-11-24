"""#1053: a Gemini prop/character sheet books the real image-call cost, not the flat Flash price."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE
from app.workers.handlers import prop_design_sheet_generation as h


def _job():
    return SimpleNamespace(
        id="job1", user_id="u1", project_id="p1",
        type=SimpleNamespace(value="prop_design_sheet"),
    )


async def _run(usage: dict | None, model: str | None):
    async def fake_generate(*_args, **_kwargs):
        # What GeminiImageProvider.generate_image leaves behind after a call.
        IMAGE_MODEL_USED.set(model)
        IMAGE_USAGE.set(usage)
        return b"png"

    credits = MagicMock()
    credits.record_credit = AsyncMock()
    queue = MagicMock()
    queue.update_job_status = AsyncMock()
    queue.update_job = AsyncMock()
    with patch.object(h, "_generate_with_gemini", side_effect=fake_generate), \
         patch.object(h, "get_job_queue_service", return_value=queue), \
         patch("app.services.credits.get_credits_service", return_value=credits):
        out = await h._stage_generate(_job(), [], [], [], [], "key", MagicMock())
    assert out == b"png"
    credits.record_credit.assert_awaited_once()
    return credits.record_credit.await_args.kwargs


@pytest.mark.asyncio
async def test_sheet_books_token_cost_of_the_pro_image_model():
    kw = await _run(
        {"model": "gemini-3-pro-image-preview", "inputTokens": 1054, "outputTokens": 1384, "thoughtTokens": 318},
        "gemini-3-pro-image-preview",
    )
    # (1054*2 + 1384*120 + 318*12) / 1e6
    assert kw["cost_usd"] == pytest.approx(0.172004)
    assert kw["provider_id"] == "gemini"
    assert kw["job_type"] == "prop_design_sheet"


@pytest.mark.asyncio
async def test_sheet_without_usage_books_the_pro_model_list_price():
    kw = await _run(None, "gemini-3-pro-image-preview")
    assert kw["cost_usd"] == pytest.approx(0.134)


@pytest.mark.asyncio
async def test_sheet_that_fell_back_to_flash_books_the_flash_price():
    kw = await _run({"model": "gemini-2.5-flash-image", "inputTokens": None, "outputTokens": None}, None)
    assert kw["cost_usd"] == pytest.approx(0.039)

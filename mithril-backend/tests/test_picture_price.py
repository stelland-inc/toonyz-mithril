"""Owner 2026-12-19: a picture is estimated at the price of who draws it (the page said $0.17 for OpenAI's $0.06 to $0.09)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.api import rc3_spend
from app.core import credit_limit
from app.services import picture_price, rc3_inflight, rc3_keyframe_start
from tests.test_rc3_inflight import _db
from tests.test_rc3_spend_gate import _credits, _settings


@pytest.fixture(params=["openai", "seedream", "seedream_5_5", "gemini"])
def price(request, monkeypatch):
    """Who draws, as the route says it; the price that must follow."""
    from app.providers.image import openai

    monkeypatch.setattr(openai, "drawing_provider", lambda text_to_video=True, task="": request.param)
    return {"openai": credit_limit.OPENAI_FRAME_USD, "seedream": credit_limit.SEEDREAM_FRAME_USD,
            "seedream_5_5": credit_limit.SEEDREAM_5_5_FRAME_USD,
            "gemini": credit_limit.FRAME_USD}[request.param]


def test_openai_is_priced_above_what_it_cost_and_below_gemini():
    assert 0.0891 < credit_limit.OPENAI_FRAME_USD < credit_limit.FRAME_USD
    assert credit_limit.picture_usd("openai") == credit_limit.OPENAI_FRAME_USD
    assert credit_limit.picture_usd() == credit_limit.FRAME_USD
    for job_type in ("rc3_frame", "rc3_image_draw"):
        assert credit_limit.estimate_usd(job_type, {"count": 3, "provider": "openai"}) == pytest.approx(3 * credit_limit.OPENAI_FRAME_USD)
        assert credit_limit.estimate_usd(job_type, {"count": 3}) == pytest.approx(3 * credit_limit.FRAME_USD)


def test_the_route_decides_per_task(monkeypatch):
    from app.providers.image import openai

    monkeypatch.setattr(openai, "drawing_provider",
                        lambda text_to_video=True, task="": "openai" if task == "keyframe_image" else "gemini")
    assert picture_price.frame_usd() == credit_limit.OPENAI_FRAME_USD
    assert picture_price.place_picture_usd() == credit_limit.FRAME_USD


def test_the_button_says_the_price_of_who_draws(price, monkeypatch):
    monkeypatch.setattr(rc3_keyframe_start, "max_auto_redraws", lambda: 1)
    found = rc3_keyframe_start._summary({}, [{"state": "ready"}] * 7)
    assert found["frameUsd"] == price
    assert found["estimateUsd"] == found["autoRedrawsUsd"] == pytest.approx(7 * price)


@pytest.mark.asyncio
async def test_the_balance_check_asks_for_the_same_price(price):
    cm, _ = _credits({"granted_usd": 7 * price - 0.01})
    with _settings(True), cm:
        await rc3_spend.enforce_spend("u", "rc3_frame", {"count": 6})
        with pytest.raises(HTTPException) as refused:
            await rc3_spend.enforce_spend("u", "rc3_frame", {"count": 7})
    assert refused.value.detail["estimateUsd"] == pytest.approx(7 * price)


@pytest.mark.asyncio
async def test_a_keyframe_still_being_drawn_holds_the_same_price(price, monkeypatch):
    db, _ = _db([SimpleNamespace(id="a", to_dict=lambda: {"type": "rc3_frame", "created_at": datetime.now(UTC)})])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)
    monkeypatch.setattr(rc3_inflight, "_chain_pictures", AsyncMock(return_value={None: 2}))
    assert await rc3_inflight.committed_usd("u") == pytest.approx(3 * price)

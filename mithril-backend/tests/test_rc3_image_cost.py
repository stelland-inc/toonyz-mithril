"""Audit P2.2 (VIS-24, VIS-T37 in code): an image call books the model that drew it, at its price.

RC3 keyframes, plates and state sheets are drawn by gemini-3-pro-image-preview, but every call was
booked at the flat ("image", "gemini") 0.039, the 2.5 Flash Image price: about 3.4 times too low.
"""

import pytest

from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE
from app.services.credits import image_call_cost
from app.workers.handlers import rc3_frame_generation as handler
from app.workers.handlers.rc3_calls import image_call
from tests.test_rc3_frame_handler import env  # noqa: F401


def test_the_cost_comes_from_the_tokens_or_the_models_list_price():
    # 1,120 output tokens is one 1K/2K image of gemini-3-pro-image-preview: $0.1344 plus input.
    assert image_call_cost("gemini-3-pro-image-preview", 3000, 1120) == pytest.approx(0.006 + 0.1344)
    assert image_call_cost("gemini-3-pro-image-preview") == 0.134
    assert image_call_cost("gemini-2.5-flash-image") == 0.039
    assert image_call_cost("imagen-3.0-generate-001", None, 999) == 0.03


def test_the_last_call_is_read_from_the_provider_context():
    IMAGE_MODEL_USED.set("gemini-3-pro-image-preview")
    IMAGE_USAGE.set({"model": "gemini-3-pro-image-preview", "inputTokens": 2000, "outputTokens": 1120})
    call = image_call()
    assert call == {"model": "gemini-3-pro-image-preview", "inputTokens": 2000, "outputTokens": 1120, "thoughtTokens": None,
                    "costUsd": pytest.approx(0.004 + 0.1344)}
    IMAGE_USAGE.set(None)


def test_rc3_turns_the_silent_fallback_off():
    assert ImageGenerateRequest(prompt="x").allow_fallback is True


@pytest.mark.asyncio
async def test_a_keyframe_books_and_records_its_real_cost(env, monkeypatch):  # noqa: F811
    real = env.provider.generate_image

    async def generate(request, api_key):
        assert request.allow_fallback is False
        image = await real(request, api_key)
        IMAGE_USAGE.set({"model": "gemini-3-pro-image-preview", "inputTokens": 5000, "outputTokens": 1120})
        return image

    monkeypatch.setattr(env.provider, "generate_image", generate)
    await handler.process_rc3_frame("frame-1")
    frame = env.runs.frame
    assert frame["costUsd"] == pytest.approx(0.01 + 0.1344)
    assert frame["imageCall"]["model"] == "gemini-3-pro-image-preview" and frame["imageCall"]["outputTokens"] == 1120
    assert env.credits.rows[-1]["cost_usd"] == pytest.approx(0.01 + 0.1344)

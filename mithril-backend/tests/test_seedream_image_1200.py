"""#1200: Seedream 4.5 — routing, the request and its reply, errors, and the price. No network."""

import base64
import contextlib
import io
import json

import httpx
import pytest
from PIL import Image

from app.config import Settings
from app.core import model_routing
from app.core.errors import ContentPolicyBlockedError, VideoJobError, classify_exception
from app.providers.image import seedream
from app.providers.image.base import ImageGenerateRequest
from app.services import cost_ledger, credits


def _settings(**kwargs):
    return Settings(_env_file=None, **kwargs)


def test_the_setting_moves_every_picture_task_and_no_text_task():
    settings = _settings(image_draw_provider="seedream", ark_api_key="k", gemini_api_key="g")
    for task in model_routing.IMAGE_TASKS:
        route = model_routing.route_for(task, settings=settings)
        assert (route.provider, route.model) == ("seedream", "seedream-4-5-251128")
    assert model_routing.route_for("storyboard_writing", settings=settings).provider != "seedream"


@pytest.mark.parametrize("openai_key, expected", [("o", "openai"), ("", "gemini")])
def test_the_ark_key_alone_changes_no_route(openai_key, expected):
    settings = _settings(ark_api_key="k", openai_api_key=openai_key, image_draw_provider="auto",
                         ai_default_provider="auto")
    assert model_routing.route_for("keyframe_image", settings=settings).provider == expected


def _png(size):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


def _answer(monkeypatch, status, body):
    sent = []

    def handle(request):
        sent.append(json.loads(request.content))
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient
    monkeypatch.setattr(seedream, "distributed_rate_limit", lambda name: contextlib.nullcontext())
    monkeypatch.setattr(seedream.httpx, "AsyncClient",
                        lambda **kw: client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(seedream, "get_settings", lambda: _settings(ark_api_key="k"))
    return sent


@pytest.mark.parametrize("ratio, asked, kept", [("16:9", "2560x1440", (1376, 768)),
                                                ("9:16", "1440x2560", (768, 1376)),
                                                ("1:1", "1920x1920", (1024, 1024))])
@pytest.mark.asyncio
async def test_it_asks_large_and_keeps_our_size_as_png(monkeypatch, ratio, asked, kept):
    sent = _answer(monkeypatch, 200, {"data": [{"b64_json": _png(tuple(int(n) for n in asked.split("x")))}]})
    drawn = await seedream.SeedreamImageProvider().generate_image(
        ImageGenerateRequest(prompt="a house", aspect_ratio=ratio, reference_images=[b"\x89PNG\r\n\x1a\nx"]), "")
    picture = Image.open(io.BytesIO(drawn))
    assert (picture.format, picture.size) == ("PNG", kept)
    assert sent[0]["size"] == asked and sent[0]["watermark"] is False
    assert sent[0]["image"][0].startswith("data:image/png;base64,")
    assert seedream.IMAGE_USAGE.get()["model"] == "seedream-4-5-251128"


@pytest.mark.parametrize("status, code, error, text, retried", [
    (400, "OutputImageSensitiveContentDetected", ContentPolicyBlockedError, "Content policy", False),
    (429, "QuotaExceeded", RuntimeError, "Quota exceeded", False),
    (404, "ModelNotOpen", VideoJobError, "not activated", False),
    (429, "RateLimitExceeded.EndpointRPMExceeded", RuntimeError, "Rate limit", True),
    (400, "InvalidParameter", VideoJobError, "rejected", False),
    (500, "InternalServiceError", RuntimeError, "service error", True),
])
@pytest.mark.asyncio
async def test_each_refusal(monkeypatch, status, code, error, text, retried):
    _answer(monkeypatch, status, {"error": {"code": code, "message": "no"}})
    with pytest.raises(error, match=text) as caught:
        await seedream.SeedreamImageProvider().generate_image(ImageGenerateRequest(prompt="x"), "")
    assert seedream.IMAGE_USAGE.get()["failed"]
    assert classify_exception(caught.value).retryable is retried


def test_a_picture_is_four_cents_as_seedream():
    assert credits.get_credit_cost("image", "seedream") == 0.04
    assert credits.image_call_cost("seedream-4-5-251128") == 0.04
    quote = cost_ledger.image_quote("seedream-4-5-251128", {"inputTokens": None, "outputTokens": None})
    assert (quote.cost_usd, cost_ledger.provider_of_model("seedream-4-5-251128")) == (0.04, "seedream")


def test_the_frontends_report_is_booked_at_four_cents():
    """What ``recordImageCredit`` posts for a Seedream picture: its model and no tokens."""
    from app.api.routes import credits as route

    body = route.RecordCreditRequest(
        job_type="background", provider_id="seedream", provider="seedream", cost_kind="image",
        model="seedream-4-5-251128", image_input_tokens_total=0, image_output_tokens=0,
        attempts=[{"attempt": 1, "provider": "seedream", "model": "seedream-4-5-251128", "status": "completed",
                   "input_tokens": 0, "output_tokens": 0}])
    [record] = route._attempt_records(body, "u", "p", "", "background")
    assert (record.cost_usd, record.provider) == (0.04, "seedream")


V55 = "dola-seedream-5-5-261028"
PNG = b"\x89PNG\r\n\x1a\nx"


@pytest.mark.parametrize("ratio, asked, kept", [("16:9", "2048x1152", (1376, 768)),
                                                ("9:16", "1152x2048", (768, 1376)),
                                                ("1:1", "1536x1536", (1024, 1024))])
@pytest.mark.asyncio
async def test_5_5_is_asked_in_its_cheapest_tier_and_booked_with_its_input_pictures(monkeypatch, ratio, asked, kept):
    from app.workers.handlers.rc3_calls import image_call

    width, height = (int(n) for n in asked.split("x"))
    assert width * height <= 2_601_123
    sent = _answer(monkeypatch, 200, {"data": [{"b64_json": _png((width, height))}]})
    drawn = await seedream.SeedreamImageProvider(V55).generate_image(
        ImageGenerateRequest(prompt="a house", aspect_ratio=ratio, reference_images=[PNG] * 4, anchor_images=[PNG]), "")
    assert Image.open(io.BytesIO(drawn)).size == kept
    assert (sent[0]["model"], sent[0]["size"], sent[0]["background"]) == (V55, asked, "opaque")
    call = image_call()
    assert (call["model"], call["inputImages"], call["costUsd"]) == (V55, 5, pytest.approx(0.06))
    quote = cost_ledger.image_quote(V55, call)
    assert quote.cost_usd == pytest.approx(0.06) and quote.actual


def test_5_5_refuses_an_eleventh_picture_before_it_is_paid():
    request = ImageGenerateRequest(prompt="x", reference_images=[PNG] * 10, anchor_images=[PNG])
    assert "max 10" in seedream.SeedreamImageProvider(V55).validate_request(request)
    assert seedream.SeedreamImageProvider().validate_request(request) is None


def test_the_frontends_5_5_report_is_booked_with_its_input_pictures():
    from app.api.routes import credits as route

    body = route.RecordCreditRequest(
        job_type="background", provider_id="seedream", provider="seedream", cost_kind="image", model=V55,
        image_input_tokens_total=0, image_output_tokens=0,
        attempts=[{"attempt": 1, "provider": "seedream", "model": V55, "status": "completed",
                   "usage": {"input_tokens": 0, "output_tokens": 0, "input_images": 2}}])
    [record] = route._attempt_records(body, "u", "p", "", "background")
    assert record.cost_usd == pytest.approx(0.036)

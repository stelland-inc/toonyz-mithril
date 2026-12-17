"""12-17: OpenAI draws every picture when ``image_draw_provider`` is "openai" (owner: "semua draw image termasuk di step 3
gunakan juga dari openAI"). No network: httpx is replaced by a stand-in that records what would be sent."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.providers.image import openai as openai_mod
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE, gemini_image_provider

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
APP = Path(__file__).resolve().parents[1] / "app"


class _Reply:
    def __init__(self, status: int, body: dict, request_id: str = "req_test"):
        self.status_code, self._body = status, body
        self.headers = {"x-request-id": request_id}
        self.text = str(body)

    def json(self):
        return self._body


class _Client:
    sent: list[dict] = []
    reply: _Reply

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kwargs):
        _Client.sent.append({"url": url, **kwargs})
        return _Client.reply


class _NoLimit:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _clean_call_record():
    """The last call's model and usage are module-level context: reset them so no later test reads this file's."""
    model, usage = IMAGE_MODEL_USED.set(None), IMAGE_USAGE.set(None)
    yield
    IMAGE_MODEL_USED.reset(model)
    IMAGE_USAGE.reset(usage)


@pytest.fixture()
def openai_on(monkeypatch):
    settings = SimpleNamespace(image_draw_provider="openai", openai_api_key="sk-test-not-real", openai_image_quality="high")
    monkeypatch.setattr(openai_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(openai_mod.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(openai_mod, "distributed_rate_limit", lambda name: _NoLimit())
    monkeypatch.setattr(openai_mod, "log_ai_call", lambda **k: None)
    _Client.sent = []
    _Client.reply = _Reply(200, {"data": [{"b64_json": base64.b64encode(PNG).decode()}],
                                 "usage": {"input_tokens": 9000, "output_tokens": 2000}})
    return settings


def _request(**overrides) -> ImageGenerateRequest:
    base = dict(prompt="Two invented people at a door.", reference_images=[PNG, PNG],
                reference_labels=["person A: face and outfit", "the room's layout guide"], aspect_ratio="16:9",
                stage="rc3_frame")
    base.update(overrides)
    return ImageGenerateRequest(**base)


def test_the_switch_picks_the_provider(monkeypatch, openai_on):
    assert openai_mod.draw_provider(gemini_image_provider) is openai_mod.openai_image_provider
    assert openai_mod.draw_provider_id() == "openai"
    openai_on.image_draw_provider = "gemini"
    assert openai_mod.draw_provider(gemini_image_provider) is gemini_image_provider
    assert openai_mod.draw_provider_id() == "gemini"


def test_default_setting_is_gemini():
    from app.config import Settings

    assert Settings.model_fields["image_draw_provider"].default == "gemini"


def test_layout_keeps_every_text_in_order_and_binds_labels_to_pictures():
    prompt, images = openai_mod.layout(_request())
    assert len(images) == 2
    assert "Two invented people at a door." in prompt
    assert prompt.count("[input image 1]") == 1 and prompt.count("[input image 2]") == 1
    # each mark sits after its own label, in the order sent
    a, b = prompt.index("person A: face and outfit"), prompt.index("the room's layout guide")
    assert a < prompt.index("[input image 1]") < b < prompt.index("[input image 2]")


def test_layout_matches_gemini_texts_verbatim():
    from app.providers.image import gemini as gemini_mod

    request = _request()
    full = gemini_mod.ACTIVE_IMAGE_PROMPT.render(prompt=request.prompt, style_prompt=request.style_prompt)
    gemini_texts = [p["text"] for p in gemini_mod.build_parts(request, full, openai_mod._Part) if "text" in p]
    prompt, _ = openai_mod.layout(request)
    stripped = re.sub(r" \[input image \d+\]", "", prompt)
    assert stripped == "\n\n".join(gemini_texts)


@pytest.mark.asyncio
async def test_pictures_go_to_edits_with_size_and_quality(openai_on):
    out = await openai_mod.openai_image_provider.generate_image(_request(), api_key="gemini-key-unused")
    assert out == PNG
    sent = _Client.sent[0]
    assert sent["url"].endswith("/images/edits")
    assert sent["data"]["model"] == "gpt-image-2.6-sunburst"
    assert sent["data"]["size"] == "1376x768" and sent["data"]["quality"] == "high"
    assert [f[0] for f in sent["files"]] == ["image[]", "image[]"]
    assert sent["headers"]["Authorization"] == "Bearer sk-test-not-real"
    assert IMAGE_MODEL_USED.get() == "gpt-image-2.6-sunburst"
    assert IMAGE_USAGE.get()["inputTokens"] == 9000 and IMAGE_USAGE.get()["outputTokens"] == 2000


@pytest.mark.asyncio
async def test_no_pictures_goes_to_generations(openai_on):
    await openai_mod.openai_image_provider.generate_image(_request(reference_images=[], reference_labels=[],
                                                                   aspect_ratio="9:16"), api_key="")
    sent = _Client.sent[0]
    assert sent["url"].endswith("/images/generations") and sent["json"]["size"] == "768x1376"
    assert sent["json"]["n"] == 1  # a number, not the form's text


@pytest.mark.asyncio
async def test_one_attempt_only_and_quota_is_not_a_rate_limit(openai_on):
    _Client.reply = _Reply(429, {"error": {"code": "insufficient_quota", "message": "no credit"}})
    with pytest.raises(RuntimeError, match="Quota exceeded"):
        await openai_mod.openai_image_provider.generate_image(_request(), api_key="")
    assert len(_Client.sent) == 1


@pytest.mark.asyncio
async def test_moderation_is_a_policy_block(openai_on):
    from app.core.errors import ContentPolicyBlockedError

    _Client.reply = _Reply(400, {"error": {"code": "moderation_blocked", "message": "blocked by the safety system"}})
    with pytest.raises(ContentPolicyBlockedError):
        await openai_mod.openai_image_provider.generate_image(_request(), api_key="")


@pytest.mark.asyncio
async def test_missing_key_never_sends(openai_on):
    openai_on.openai_api_key = ""
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        await openai_mod.openai_image_provider.generate_image(_request(), api_key="")
    assert _Client.sent == []


def test_cost_is_booked_from_the_provider_usage(monkeypatch):
    from app.workers.handlers.rc3_calls import image_call

    IMAGE_MODEL_USED.set("gpt-image-2.6-sunburst")
    IMAGE_USAGE.set({"model": "gpt-image-2.6-sunburst", "inputTokens": 9000, "outputTokens": 2000})
    call = image_call()
    assert call["model"] == "gpt-image-2.6-sunburst"
    assert call["costUsd"] == pytest.approx((9000 * 8 + 2000 * 30) / 1e6)


def test_flat_price_for_openai():
    from app.services.credits import OPENAI_IMAGE_FLAT_USD, get_credit_cost

    assert get_credit_cost("image", "openai") == OPENAI_IMAGE_FLAT_USD
    assert get_credit_cost("background", "openai") == OPENAI_IMAGE_FLAT_USD


# Every picture the Step 1–7 pipeline draws goes through the switch: no module draws with the Gemini provider directly.
DRAWING_MODULES = [
    "workers/handlers/rc3_frame_generation.py",
    "workers/handlers/image_generation.py",
    "workers/handlers/bg_generation.py",
    "workers/handlers/prop_design_sheet_generation.py",
    "services/rc3_bible_views.py",
    "services/rc3_background_views.py",
    "api/routes/rc3_world.py",
    "api/routes/render_3d.py",
    "api/routes/anime_bg.py",
    "core/lighting_panels.py",
]


@pytest.mark.parametrize("module", DRAWING_MODULES)
def test_every_draw_goes_through_the_switch(module):
    text = (APP / module).read_text()
    assert "draw_provider(gemini_image_provider).generate_image(" in text
    assert re.search(r"(?<!draw_provider\()gemini_image_provider\.generate_image\(", text) is None


def test_no_other_module_draws_with_the_gemini_provider_directly():
    found = []
    for path in APP.rglob("*.py"):
        if path.name in ("gemini.py", "openai.py") and path.parent.name == "image":
            continue
        if re.search(r"(?<!draw_provider\()gemini_image_provider\.generate_image\(", path.read_text()):
            found.append(str(path.relative_to(APP)))
    assert found == []


def test_object_sheets_drawn_by_openai_show_the_object_alone():
    from app.workers.handlers.prop_design_sheet_generation import OBJECT_ONLY, object_only

    prompt = ("anime 2d style white background. 2d anime white product sheet of 은검 in Modern setting, a silver sword, "
              "front view, side view, top view, high quality, character design sheet style, shading detail, no text.")
    out = object_only(prompt)
    assert "character design sheet style" not in out and "object design sheet layout" in out
    assert out.endswith(OBJECT_ONLY) and "no people" in out


@pytest.mark.asyncio
async def test_the_object_rule_is_added_only_when_openai_draws(monkeypatch):
    from app.workers.handlers import prop_design_sheet_generation as handler

    sent = []

    class _Provider:
        def validate_request(self, request):
            return None

        async def generate_image(self, request, api_key):
            sent.append(request.prompt)
            return PNG

    monkeypatch.setattr(handler, "draw_provider", lambda default: _Provider())
    job = SimpleNamespace(id="j", prop_category="object", aspect_ratio="16:9", prompt="product sheet of a cup, "
                          "character design sheet style")
    for provider in ("gemini", "openai"):
        monkeypatch.setattr(handler, "draw_provider_id", lambda: provider)
        await handler._generate_with_gemini(job, [], [], [], [], "k")
    assert sent[0] == job.prompt  # the Gemini path sends the prompt as it was
    assert sent[1] == handler.object_only(job.prompt)

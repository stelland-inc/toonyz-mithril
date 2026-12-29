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


def test_default_is_openai_when_its_key_is_set(openai_on):
    from app.config import Settings

    assert Settings.model_fields["image_draw_provider"].default == "auto"
    openai_on.image_draw_provider = "auto"
    assert openai_mod.drawing_provider() == "openai" and openai_mod.draw_provider_id() == "openai"
    openai_on.openai_api_key = ""  # a server without the key keeps drawing with Gemini
    assert openai_mod.drawing_provider() != "openai"
    assert openai_mod.draw_provider(gemini_image_provider) is gemini_image_provider
    openai_on.image_draw_provider = "OpenAI"  # the explicit choice wins, key or not
    assert openai_mod.drawing_provider() == "openai"


def test_tests_draw_with_gemini_whatever_the_env_file_says():
    import os

    assert os.environ["IMAGE_DRAW_PROVIDER"] == "gemini"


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


@pytest.mark.asyncio
async def test_a_drawn_call_can_be_stored_in_firestore(openai_on):
    """12-18 (M-6): the keyframe writes ``image_call()`` to its frame doc; a ``Usage`` object in an attempt failed the
    whole job after the picture was paid for ("Cannot convert to a Firestore Value")."""
    from google.cloud.firestore_v1 import _helpers

    from app.services import cost_ledger
    from app.workers.handlers.rc3_calls import image_call

    await openai_mod.openai_image_provider.generate_image(_request(), api_key="")
    call = image_call()
    attempt = call["attempts"][0]
    assert isinstance(attempt["usage"], dict) and attempt["usage"]["input_tokens"] == 9000
    _helpers.encode_dict(call)  # raises on a value Firestore cannot store
    # The ledger reads the dict as it read the object.
    assert cost_ledger.attempt_status(attempt) == cost_ledger.COMPLETED
    assert cost_ledger.token_usage(attempt["usage"]).input_tokens == 9000


def test_flat_price_for_openai():
    from app.services.credits import OPENAI_IMAGE_FLAT_USD, get_credit_cost

    assert get_credit_cost("image", "openai") == OPENAI_IMAGE_FLAT_USD
    assert get_credit_cost("background", "openai") == OPENAI_IMAGE_FLAT_USD


# The text-to-video flow's drawing modules (owner 12-17: OpenAI only for that flow, Steps 1-7). Every draw in them goes
# through the switch; the prop sheet handler, shared with other pages, passes whether the job came from the flow.
DRAWING_MODULES = [
    "workers/handlers/rc3_frame_generation.py",
    "workers/handlers/prop_design_sheet_generation.py",
    "services/rc3_bible_views.py",
    "services/rc3_background_views.py",
    "api/routes/rc3_world.py",
]
# 12-17 (OpenAI migration brief, task 5): the general picture tools moved onto the routed switch too, each with its task
# (they were Gemini-only above). Their own-key requests stay on Gemini, so they keep one direct Gemini call.
ROUTED_TOOL_MODULES = {
    "workers/handlers/image_generation.py": "final_asset_image",
    "workers/handlers/bg_generation.py": "background_image",
    "api/routes/render_3d.py": "final_asset_image",
    "api/routes/anime_bg.py": "background_image",
    "core/lighting_panels.py": "character_sheet_image",
}
# Still Gemini only (manga, colorizer, inpaint, storyboard editor, webtoon reframe): they never call the switch.
GEMINI_ONLY_MODULES = [
    "workers/handlers/panel_generation.py",
    "workers/handlers/panel_colorizer_generation.py",
    "providers/image/inpaint.py",
    "workers/handlers/storyboard_editor_generation.py",
    "workers/handlers/webtoon_reframe_generation.py",
]
_DIRECT = r"(?<!draw_provider\()gemini_image_provider\.generate_image\("
_TASK = r'(, task=("\w+"|_draw_task\(job\)))'


@pytest.mark.parametrize("module", DRAWING_MODULES)
def test_every_draw_of_the_flow_goes_through_the_switch(module):
    text = (APP / module).read_text()
    # 12-17 (OpenAI migration): every draw names its routed task (``app.core.model_routing``).
    assert re.search(r"draw_provider\(gemini_image_provider(, text_to_video=_text_to_video\(job\))?" + _TASK
                     + r"\)\.generate_image\(", text)
    assert re.search(_DIRECT, text) is None
    assert "draw_provider(gemini_image_provider)" not in text and "draw_provider_id()" not in text


@pytest.mark.parametrize("module,task", sorted(ROUTED_TOOL_MODULES.items()))
def test_the_general_picture_tools_go_through_the_routed_switch(module, task):
    text = (APP / module).read_text()
    assert f'draw_provider(gemini_image_provider, task="{task}")' in text


@pytest.mark.parametrize("module", GEMINI_ONLY_MODULES)
def test_other_tools_keep_gemini(module):
    text = (APP / module).read_text()
    assert "draw_provider" not in text and "providers.image.openai" not in text


def test_the_switch_is_off_outside_the_flow(openai_on):
    assert openai_mod.drawing_provider() == "openai" and openai_mod.drawing_provider(text_to_video=False) == "gemini"
    assert openai_mod.draw_provider(gemini_image_provider, text_to_video=False) is gemini_image_provider
    assert openai_mod.draw_provider_id(text_to_video=False) == "gemini"


def test_a_prop_sheet_is_drawn_by_openai_only_for_the_flow(openai_on):
    from app.workers.handlers.prop_design_sheet_generation import _text_to_video

    assert _text_to_video(SimpleNamespace(draw_flow="text_to_video"))
    assert not _text_to_video(SimpleNamespace(draw_flow=None)) and not _text_to_video(SimpleNamespace())


def test_the_flow_mark_travels_from_the_request_to_the_job():
    from app.models.job import PropDesignSheetJobSubmitRequest

    base = dict(project_id="p", prop_id="x", prop_name="cup", category="object", prompt="a cup")
    assert PropDesignSheetJobSubmitRequest(**base, draw_flow="text_to_video").draw_flow == "text_to_video"
    assert PropDesignSheetJobSubmitRequest(**base).draw_flow is None
    with pytest.raises(ValueError):
        PropDesignSheetJobSubmitRequest(**base, draw_flow="manga")
    src = (APP / "services/firestore.py").read_text()
    assert '"style_text", "draw_flow")' in src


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

    monkeypatch.setattr(handler, "draw_provider", lambda default, text_to_video=True, task=None: _Provider())
    job = SimpleNamespace(id="j", prop_category="object", aspect_ratio="16:9", draw_flow="text_to_video",
                          prompt="product sheet of a cup, "
                          "character design sheet style")
    for provider in ("gemini", "openai"):
        monkeypatch.setattr(handler, "draw_provider_id", lambda text_to_video=True, task=None: provider)
        await handler._generate_with_gemini(job, [], [], [], [], "k")
    assert sent[0] == job.prompt  # the Gemini path sends the prompt as it was
    assert sent[1] == handler.object_only(job.prompt)

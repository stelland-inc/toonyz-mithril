"""Image-model audit (IM-1..IM-6, owner 2026-11-18): the Gemini image preview models are replaced.

Pro class -> ``gemini-3-pro-image``, Flash class -> ``gemini-3.1-flash-image``, the dead Imagen fallback is removed,
and both models are priced. Offline only: every Gemini client here is a fake, nothing reaches Google.
"""

import asyncio
import base64
import inspect
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_storyboard
from app.core.image_models import GEMINI_IMAGE_FLASH_MODEL, GEMINI_IMAGE_PRO_MODEL
from app.prompts import image as image_prompts
from app.prompts import panel as panel_prompts
from app.prompts import panel_colorizer as colorizer_prompts
from app.prompts import prop_head_crop as head_crop_prompts
from app.prompts import webtoon_reframe as reframe_prompts
from app.providers.image import gemini as gemini_module
from app.providers.image import inpaint
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE, GeminiImageProvider
from app.services import credits
from app.workers.handlers import panel_colorizer_generation as colorizer
from app.workers.handlers import panel_generation as panel
from app.workers.handlers import rc3_calls
from app.workers.handlers import webtoon_reframe_generation as reframe

APP = Path(__file__).resolve().parents[1] / "app"
RETIRED = ("gemini-3-pro-image-preview", "gemini-3.1-flash-image-preview", "imagen-3.0-generate-001")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PNG_B64 = base64.b64encode(PNG).decode()


def test_the_approved_models():
    assert GEMINI_IMAGE_PRO_MODEL == "gemini-3-pro-image"
    assert GEMINI_IMAGE_FLASH_MODEL == "gemini-3.1-flash-image"


def test_no_app_code_names_a_retired_image_model():
    """Only the price table keeps the retired ids, so past records stay priceable (IM-5). The constants module names
    them in its docstring (its values are checked above), and one docstring records a measurement made on the preview."""
    found = []
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        if rel in ("services/credits.py", "core/image_models.py"):
            continue
        for line in path.read_text().splitlines():
            if any(model in line for model in RETIRED) and not line.startswith("Measured on "):
                found.append((rel, line.strip()))
    assert found == []


def test_the_imagen_fallback_is_gone():
    source = inspect.getsource(gemini_module)
    assert "generate_images" not in source and "GenerateImagesConfig" not in source
    assert not hasattr(GeminiImageProvider(), "fallback_model_name")


def test_every_label_and_record_names_the_new_models():
    assert GeminiImageProvider().model_name == GEMINI_IMAGE_PRO_MODEL
    assert rc3_storyboard.IMAGE_MODEL_ID == GEMINI_IMAGE_PRO_MODEL
    assert image_prompts.MODEL_NAME == panel_prompts.MODEL_NAME == GEMINI_IMAGE_PRO_MODEL
    assert colorizer_prompts.MODEL_NAME == head_crop_prompts.MODEL_NAME == GEMINI_IMAGE_PRO_MODEL
    assert reframe_prompts.MODEL_NAME == reframe._GEMINI_MODEL == GEMINI_IMAGE_FLASH_MODEL
    assert "model=GEMINI_IMAGE_FLASH_MODEL" in inspect.getsource(inpaint.generate_inpaint_panel)


# --- the shared provider ---------------------------------------------------------------------------------------------


class _FakeTypes:
    class Part:
        @staticmethod
        def from_text(text):
            return SimpleNamespace(text=text)

        @staticmethod
        def from_bytes(data, mime_type):
            return SimpleNamespace(data=data, mime_type=mime_type)

    Content = staticmethod(lambda role, parts: SimpleNamespace(role=role, parts=parts))
    GenerateContentConfig = staticmethod(lambda **kw: SimpleNamespace(**kw))
    ImageConfig = staticmethod(lambda **kw: SimpleNamespace(**kw))


@asynccontextmanager
async def _no_rate_limit(_name):
    yield


def _fake_provider_client(monkeypatch, fail: str | None = None) -> dict[str, list]:
    calls: dict[str, list] = {"generate_content": [], "generate_images": []}

    class Models:
        def generate_content(self, model, contents, config):
            calls["generate_content"].append(model)
            if fail:
                raise RuntimeError(fail)
            part = SimpleNamespace(inline_data=SimpleNamespace(data=PNG))
            return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))],
                                   usage_metadata=SimpleNamespace(prompt_token_count=560, candidates_token_count=1120,
                                                                  thoughts_token_count=300))

        def generate_images(self, **kwargs):
            calls["generate_images"].append(kwargs.get("model"))
            raise AssertionError("no fallback model may be called")

    monkeypatch.setattr(gemini_module, "types", _FakeTypes)
    monkeypatch.setattr(gemini_module, "distributed_rate_limit", _no_rate_limit)
    monkeypatch.setattr(gemini_module.genai, "Client", lambda api_key: SimpleNamespace(models=Models()))
    return calls


def test_the_provider_draws_and_books_with_the_pro_model(monkeypatch):
    calls = _fake_provider_client(monkeypatch)

    async def run():
        image = await GeminiImageProvider().generate_image(ImageGenerateRequest(prompt="a room"), "key")
        return image, IMAGE_MODEL_USED.get(), rc3_calls.image_call()

    image, used, call = asyncio.run(run())
    assert image == PNG and calls["generate_content"] == [GEMINI_IMAGE_PRO_MODEL] and used == GEMINI_IMAGE_PRO_MODEL
    assert call["model"] == GEMINI_IMAGE_PRO_MODEL
    assert call["costUsd"] == credits.image_call_cost(GEMINI_IMAGE_PRO_MODEL, 560, 1120, 300)
    assert call["costUsd"] != credits.DEFAULT_COST_USD


@pytest.mark.parametrize("error", ["404 NOT_FOUND. models/gemini-3-pro-image is not found", "403 PERMISSION_DENIED"])
@pytest.mark.parametrize("references", [[], [PNG]], ids=["text-only", "with-reference"])
def test_a_refused_or_missing_model_is_raised_without_a_fallback(monkeypatch, error, references):
    """The old fallback condition (403/404, fallback allowed, no references) now raises like any other error."""
    calls = _fake_provider_client(monkeypatch, fail=error)
    request = ImageGenerateRequest(prompt="a room", reference_images=references)
    assert request.allow_fallback is True

    async def run():
        with pytest.raises(RuntimeError, match="Generation failed"):
            await GeminiImageProvider().generate_image(request, "key")
        return IMAGE_MODEL_USED.get(), IMAGE_USAGE.get()

    used, usage = asyncio.run(run())
    # No picture was drawn. 12-17 (cost ledger, CONTRACTS §6): the failed attempt is listed for the ledger, as the
    # OpenAI provider does, with no usage (nothing to charge); it is never a drawn picture's usage.
    assert used is None
    assert usage["failed"] is True and usage["inputTokens"] is None and usage["outputTokens"] is None
    assert [(a["status"], a["usage"]) for a in usage["attempts"]] == [("failed", None)]
    assert calls == {"generate_content": [GEMINI_IMAGE_PRO_MODEL], "generate_images": []}


def test_an_image_call_without_usage_is_booked_as_the_pro_model():
    async def run():
        IMAGE_MODEL_USED.set(None)
        IMAGE_USAGE.set(None)
        return rc3_calls.image_call()

    call = asyncio.run(run())
    assert call["model"] == GEMINI_IMAGE_PRO_MODEL and call["costUsd"] == 0.134


# --- the direct calls ------------------------------------------------------------------------------------------------


def _fake_genai(monkeypatch) -> list[str]:
    import google.genai as genai

    asked: list[str] = []

    class AioModels:
        async def generate_content(self, model, contents, config):
            asked.append(model)
            part = SimpleNamespace(inline_data=SimpleNamespace(data=PNG, mime_type="image/png"), text=None)
            return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))],
                                   usage_metadata=None)

    monkeypatch.setattr(genai, "Client", lambda api_key: SimpleNamespace(aio=SimpleNamespace(models=AioModels())))
    # The handlers import ``types`` inside the function; other tests can leave the real module's classes mocked.
    monkeypatch.setattr(genai, "types", _FakeTypes)
    return asked


def test_panel_generation_uses_the_new_models(monkeypatch):
    asked = _fake_genai(monkeypatch)
    asyncio.run(panel._generate_panel_image_gemini(PNG_B64, "image/png", "p", "16:9", "key"))
    asyncio.run(panel._generate_panel_image_gemini_flash(PNG_B64, "image/png", "p", "16:9", "key"))
    assert asked == [GEMINI_IMAGE_PRO_MODEL, GEMINI_IMAGE_FLASH_MODEL]


def test_the_colorizer_uses_the_new_models(monkeypatch):
    asked = _fake_genai(monkeypatch)
    refs = [{"base64": PNG_B64, "mime_type": "image/png"}]
    for provider_id in ("gemini", "gemini_flash"):
        asyncio.run(colorizer.generate_colorized_image_for_provider(
            provider_id, PNG_B64, "image/png", "p", "16:9", refs, "key"))
    assert asked == [GEMINI_IMAGE_PRO_MODEL, GEMINI_IMAGE_FLASH_MODEL]


def test_the_webtoon_reframe_uses_the_flash_model(monkeypatch):
    asked = _fake_genai(monkeypatch)
    asyncio.run(reframe._call_gemini_generate([(PNG, "image/png")], "p", "key", aspect_ratio="9:16"))
    assert asked == [GEMINI_IMAGE_FLASH_MODEL]


# --- prices (IM-5) ---------------------------------------------------------------------------------------------------


def test_both_models_are_priced_with_their_thinking_rate():
    assert credits.image_call_cost(GEMINI_IMAGE_PRO_MODEL) == 0.134
    assert credits.image_call_cost(GEMINI_IMAGE_FLASH_MODEL) == 0.067
    # Per token: input, image output and thinking (billed at the text output rate).
    assert credits.image_call_cost(GEMINI_IMAGE_PRO_MODEL, 1000, 1120, 200) == pytest.approx(
        (1000 * 2.00 + 1120 * 120.00 + 200 * 12.00) / 1_000_000)
    assert credits.image_call_cost(GEMINI_IMAGE_FLASH_MODEL, 1000, 1120, 200) == pytest.approx(
        (1000 * 0.50 + 1120 * 60.00 + 200 * 3.00) / 1_000_000)


def test_the_retired_rows_stay_for_past_records():
    assert credits.image_call_cost("gemini-3-pro-image-preview") == 0.134
    assert credits.image_call_cost("imagen-3.0-generate-001") == 0.03

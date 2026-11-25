"""RC4 E2-6 (V-D): the provider step of a Bible view action, with every provider, S3 call and credit booking faked.

No network, no provider, no real store. The Gemini image provider is driven through its own ``generate_image`` with a
fake SDK client, to show the per-request model (V-8) and that the default is unchanged.
"""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.core import rc3_bible_views as bible_views
from app.providers.image import gemini as gemini_module
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE, GeminiImageProvider
from app.services import credits
from app.services import rc3_bible_views as service
from app.workers.handlers import rc3_calls

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
# Image-model audit IM-1: the provider's own model is the stable Pro image model.
PROVIDER_DEFAULT = "gemini-3-pro-image"
OTHER_MODEL = "gemini-3-pro-image-preview"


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


def _drive_provider(monkeypatch, request):
    """Run the real ``generate_image`` against a fake SDK client; returns the models it was asked for."""
    asked = []

    class Models:
        def generate_content(self, model, contents, config):
            asked.append(model)
            part = SimpleNamespace(inline_data=SimpleNamespace(data=PNG))
            return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))],
                                   usage_metadata=SimpleNamespace(prompt_token_count=560, candidates_token_count=1120,
                                                                  thoughts_token_count=500))

    monkeypatch.setattr(gemini_module, "types", _FakeTypes)
    monkeypatch.setattr(gemini_module, "distributed_rate_limit", _no_rate_limit)
    monkeypatch.setattr(gemini_module, "get_settings", lambda: SimpleNamespace(image_reference_roles_enabled=False))
    monkeypatch.setattr(gemini_module.genai, "Client", lambda api_key: SimpleNamespace(models=Models()))

    async def run():
        image = await GeminiImageProvider().generate_image(request, "key")
        # what the ledger reads, in the same task (context variables do not leave ``asyncio.run``)
        return image, IMAGE_MODEL_USED.get(), (IMAGE_USAGE.get() or {}).get("model"), rc3_calls.image_call()

    image, used, usage_model, call = asyncio.run(run())
    return asked, image, used, usage_model, call


# --- V-8: a per-request model on the shared provider, its default unchanged ------------------------------------------


def test_a_request_without_a_model_keeps_the_providers_own_model(monkeypatch):
    assert ImageGenerateRequest(prompt="p").model is None
    asked, image, used, usage_model, _call = _drive_provider(monkeypatch, ImageGenerateRequest(prompt="a room",
                                                                                              allow_fallback=False))
    assert asked == [PROVIDER_DEFAULT] and image == PNG and used == usage_model == PROVIDER_DEFAULT
    assert GeminiImageProvider().model_name == PROVIDER_DEFAULT


def test_a_request_with_a_model_is_drawn_and_recorded_with_that_model(monkeypatch):
    asked, _image, used, usage_model, call = _drive_provider(
        monkeypatch, ImageGenerateRequest(prompt="a room", model="gemini-3-pro-image", allow_fallback=False))
    assert asked == ["gemini-3-pro-image"] and used == usage_model == "gemini-3-pro-image"
    assert call["model"] == "gemini-3-pro-image"
    assert call["costUsd"] == credits.image_call_cost("gemini-3-pro-image", 560, 1120, 500)


# --- the drawing step --------------------------------------------------------------------------------------------


PLAN = {"wall": "E", "viewId": "view_abc", "imageKey": "rc3-bible/series/S1/environments/env/views/view_abc.png",
        "prompt": "show its E wall", "note": "", "referenceViewId": "view_master",
        "referenceImageRef": "s3://master.png", "aspectRatio": "16:9", "model": "gemini-3-pro-image"}


class _Ledger:
    def __init__(self):
        self.rows = []

    async def record_credit(self, **row):
        self.rows.append(row)


class _Fakes:
    def __init__(self, monkeypatch, *, drawn_model="gemini-3-pro-image", fail_draw=False, fail_upload=False):
        self.downloads, self.requests, self.uploads, self.ledger = [], [], [], _Ledger()

        async def download(ref):
            self.downloads.append(ref)
            return PNG

        async def upload(data, key, mime):
            if fail_upload:
                raise RuntimeError("s3 down")
            self.uploads.append((key, mime, data))
            return f"https://bucket/{key}"

        class Provider:
            validate_request = staticmethod(GeminiImageProvider().validate_request)

            @staticmethod
            async def generate_image(request, api_key):
                self.requests.append(request)
                if fail_draw:
                    raise RuntimeError("ContentPolicyBlockedError: blocked")
                IMAGE_MODEL_USED.set(drawn_model)
                IMAGE_USAGE.set({"model": drawn_model, "inputTokens": 560, "outputTokens": 1120, "thoughtTokens": 500})
                return PNG

        monkeypatch.setattr(service, "download_image", download)
        monkeypatch.setattr(service, "upload_image", upload)
        monkeypatch.setattr(service, "gemini_image_provider", Provider)
        monkeypatch.setattr(service, "validate_image_output", lambda image: None)
        monkeypatch.setattr(service, "get_credits_service", lambda: self.ledger)


def _draw(**kw):
    return asyncio.run(service.draw(PLAN, api_key=kw.get("api_key", "key"), owner_uid="u1", root="series/S1",
                                    request_id="req-draw-east"))


def test_a_drawing_sends_the_bible_model_the_master_as_its_one_reference_and_never_a_fallback(monkeypatch):
    fakes = _Fakes(monkeypatch)
    out = _draw()
    [request] = fakes.requests
    assert (request.model, request.aspect_ratio, request.allow_fallback) == ("gemini-3-pro-image", "16:9", False)
    assert request.reference_images == [PNG] and request.reference_labels == ["the room's master view"]
    assert request.prompt == "show its E wall" and fakes.downloads == ["s3://master.png"]
    assert fakes.uploads == [(PLAN["imageKey"], "image/png", PNG)] and PLAN["imageKey"].startswith("rc3-bible/")
    cost = credits.image_call_cost("gemini-3-pro-image", 560, 1120, 500)
    assert out == {"imageRef": f"https://bucket/{PLAN['imageKey']}", "costUsd": cost, "model": "gemini-3-pro-image"}
    assert fakes.ledger.rows == [{"user_id": "u1", "project_id": "series/S1", "job_id": "req-draw-east",
                                  "job_type": "rc3_bible_view_draw", "provider_id": "gemini", "cost_usd": cost,
                                  "update_job_doc": False}]


def test_a_failed_drawing_books_nothing_and_stores_nothing(monkeypatch):
    fakes = _Fakes(monkeypatch, fail_draw=True)
    with pytest.raises(service.ViewProviderError) as err:
        _draw()
    assert err.value.code == "provider_error" and err.value.cost_usd == 0.0
    assert fakes.uploads == [] and fakes.ledger.rows == []


def test_a_drawing_that_cannot_be_stored_reports_what_was_paid(monkeypatch):
    fakes = _Fakes(monkeypatch, fail_upload=True)
    with pytest.raises(service.ViewProviderError) as err:
        _draw()
    assert err.value.code == "store_error" and err.value.cost_usd > 0 and len(fakes.ledger.rows) == 1


def test_a_drawing_by_another_model_is_refused_after_booking_it(monkeypatch):
    fakes = _Fakes(monkeypatch, drawn_model=OTHER_MODEL)
    with pytest.raises(service.ViewProviderError) as err:
        _draw()
    assert err.value.code == "model_mismatch" and fakes.uploads == [] and len(fakes.ledger.rows) == 1


def test_no_key_calls_nothing(monkeypatch):
    fakes = _Fakes(monkeypatch)
    with pytest.raises(service.ViewProviderError, match="no_key"):
        _draw(api_key="")
    assert fakes.requests == fakes.downloads == fakes.uploads == []


# --- the check step ----------------------------------------------------------------------------------------------


CHECK_PLAN = {"viewId": "view_abc", "wall": "E", "imageRef": "s3://view.png", "model": "gemini-3.5-flash-lite",
              "payload": {"wall": "E", "expected": [{"element": "desk", "count": 1}], "otherWalls": ["bed"]}}


def _check_fakes(monkeypatch, reply):
    calls, records, ledger = [], [], _Ledger()

    class Llm:
        async def generate_structured(self, model, user, schema, **kw):
            calls.append({"model": model, "schema": schema, **kw})
            return reply, SimpleNamespace(input_tokens=3000, output_tokens=800, thinking_tokens=0, total_tokens=3800)

    async def download(ref):
        return PNG

    async def record(key, data):
        records.append(key)

    monkeypatch.setattr(service, "download_image", download)
    monkeypatch.setattr(service, "get_llm_provider", lambda provider_id: Llm())
    monkeypatch.setattr(service, "get_credits_service", lambda: ledger)
    monkeypatch.setattr(rc3_calls, "upload_json_object", record)
    return calls, records, ledger


def _check():
    return asyncio.run(service.check(CHECK_PLAN, api_key="key", owner_uid="u1", root="series/S1",
                                     request_id="req-check-east"))


def test_a_check_reads_the_view_with_the_bible_vision_model_at_its_least_thinking_and_books_it(monkeypatch):
    reply = {"counts": [{"element": "desk", "count": 1}], "extra": [], "people": 0}
    calls, records, ledger = _check_fakes(monkeypatch, reply)
    out = _check()
    [call] = calls
    assert call["model"] == "gemini-3.5-flash-lite" and call["thinking_budget"] == 0  # D-5: MINIMAL on 3.5 Flash-Lite
    assert call["schema"] == bible_views.check_schema() and call["meta"]["stage"] == "rc3_bible_view_check"
    cost = credits.get_text_cost("gemini-3.5-flash-lite", 3000, 800, 0)
    assert out == {"reply": reply, "costUsd": cost}
    assert records == ["rc3-bible/series/S1/view-checks/req-check-east/check.json"]
    assert [(r["job_type"], r["provider_id"], r["cost_usd"]) for r in ledger.rows] == [
        ("rc3_bible_view_check", "gemini_text", cost)]


def test_an_unusable_check_reply_is_paid_for_and_reported(monkeypatch):
    _calls, _records, ledger = _check_fakes(monkeypatch, {"counts": "x"})
    with pytest.raises(service.ViewProviderError) as err:
        _check()
    assert err.value.code == "provider_error" and err.value.cost_usd > 0 and len(ledger.rows) == 1

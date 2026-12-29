"""OpenAI image provider (12-17, owner: "semua draw image termasuk di step 3 gunakan juga dari openAI").

Draws with ``OPENAI_IMAGE_MODEL`` when ``image_draw_provider`` is "openai". The request is the one the Gemini provider
would send, built by the same ``build_parts`` (prompt wrapper, labels, roles, anchors, the edit source, the layout page,
negatives), then laid out for the Images API, which takes one prompt and an ordered list of pictures with no text
between them:

- every text part, in order, joined with blank lines;
- after each picture's own label, " [input image k]": the label stays bound to its picture (the cross-model benchmark's
  rule, X-2: every Gemini text verbatim and in order, the same pictures in the same order).

With pictures it is ``/v1/images/edits``; with none, ``/v1/images/generations``. One attempt: no retry here (the job's
own retry rules apply, as with Gemini). The model and the token usage go to the same ``IMAGE_MODEL_USED`` and
``IMAGE_USAGE`` the ledger reads, so every call is booked at its real cost.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Any

import httpx

from app.config import get_settings
from app.core.errors import ContentPolicyBlockedError
from app.core.image_models import OPENAI_IMAGE_MODEL
from app.core.rate_limiter import distributed_rate_limit
from app.prompts.image import ACTIVE_IMAGE_PROMPT
from app.providers.image.base import ImageGenerateRequest, ImageProvider, ImageProviderConstraints
from app.providers.image.gemini import (
    GEMINI_IMAGE_CONSTRAINTS,
    IMAGE_MODEL_USED,
    IMAGE_USAGE,
    build_parts,
)
from app.providers.llm.base import Usage, now_iso, record_attempt
from app.services.gemini import log_ai_call

logger = logging.getLogger(__name__)

API = "https://api.openai.com/v1/images"
# Multiples of 16, as the API asks; 16:9 is the benchmark's 1376x768 (the Gemini keyframes' own size).
SIZES = {"16:9": "1376x768", "9:16": "768x1376", "1:1": "1024x1024"}
TIMEOUT_SECONDS = 600.0
_SEMAPHORE = asyncio.Semaphore(4)


class _Part:
    """What ``build_parts`` builds, kept as plain data."""

    @staticmethod
    def from_text(text: str) -> dict[str, Any]:
        return {"text": text}

    @staticmethod
    def from_bytes(data: bytes, mime_type: str) -> dict[str, Any]:
        return {"bytes": data, "mime": mime_type}


def layout(request: ImageGenerateRequest) -> tuple[str, list[tuple[bytes, str]]]:
    """The Images API's prompt and pictures for ``request``: ``build_parts``' texts joined with blank lines, each picture
    after its label marked " [input image k]" (k counts from 1 in the order sent)."""
    full_prompt = ACTIVE_IMAGE_PROMPT.render(prompt=request.prompt, style_prompt=request.style_prompt)
    parts = build_parts(request, full_prompt, _Part, logger)
    texts: list[str] = []
    images: list[tuple[bytes, str]] = []
    for part in parts:
        if "text" in part:
            texts.append(part["text"])
            continue
        images.append((part["bytes"], part["mime"]))
        mark = f"[input image {len(images)}]"
        texts[-1:] = [f"{texts[-1]} {mark}"] if texts else [mark]
    return "\n\n".join(texts), images


def image_usage(usage: dict[str, Any], model: str, request_id: str | None) -> Usage:
    """The Images API's ``usage`` as a ``Usage`` (picture and cached input are parts of ``input_tokens``)."""
    details = usage.get("input_tokens_details") or {}
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    return Usage(input_tokens=input_tokens, output_tokens=output_tokens,
                 total_tokens=int(usage.get("total_tokens") or input_tokens + output_tokens),
                 cached_input_tokens=int(details.get("cached_tokens") or 0),
                 input_image_tokens=int(details.get("image_tokens") or 0),
                 provider="openai", model=model, request_id=request_id)


def _extension(mime: str) -> str:
    return {"image/jpeg": "jpg", "image/webp": "webp"}.get(mime, "png")


class OpenAIImageProvider(ImageProvider):
    def __init__(self, model: str | None = None) -> None:
        # A task's ``<TASK>_MODEL`` may name another OpenAI image model (``draw_provider``); the default is the owner's.
        self._model = model or OPENAI_IMAGE_MODEL

    @property
    def id(self) -> str:
        return "openai"

    @property
    def name(self) -> str:
        return "OpenAI image"

    @property
    def description(self) -> str:
        return "OpenAI's image model, with the same pictures and labels the Gemini provider sends"

    @property
    def model_name(self) -> str:
        return self._model

    def get_constraints(self) -> ImageProviderConstraints:
        # the same limits as Gemini, so every request is composed exactly as before
        return GEMINI_IMAGE_CONSTRAINTS

    async def generate_image(self, request: ImageGenerateRequest, api_key: str) -> bytes:
        """One picture. ``api_key`` is the caller's Gemini key and is not used: the OpenAI key is the setting's.

        CONTRACTS §6: the attempt (one: no retry here) is in ``IMAGE_USAGE["attempts"]``, set on success and on failure,
        with the usage the API returned, its request id, the HTTP status and the error kind."""
        IMAGE_MODEL_USED.set(None)
        IMAGE_USAGE.set(None)
        problem = self.validate_request(request)
        if problem:
            raise ValueError(problem)
        settings = get_settings()
        key = settings.openai_api_key
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set: OpenAI cannot draw (image_draw_provider is \"openai\").")
        prompt, images = layout(request)
        form = {"model": self.model_name, "prompt": prompt, "n": "1", "size": SIZES[request.aspect_ratio],
                "quality": settings.openai_image_quality, "output_format": "png"}
        started = time.monotonic()
        started_at = now_iso()
        attempts: list[dict[str, Any]] = []
        try:
            async with distributed_rate_limit("openai_image"), _SEMAPHORE:
                async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                    if images:
                        files = [("image[]", (f"input_{k}.{_extension(mime)}", data, mime))
                                 for k, (data, mime) in enumerate(images, 1)]
                        reply = await client.post(f"{API}/edits", headers={"Authorization": f"Bearer {key}"},
                                                  data=form, files=files)
                    else:
                        reply = await client.post(f"{API}/generations", headers={"Authorization": f"Bearer {key}"},
                                                  json={**form, "n": 1})  # JSON wants a number
        except Exception as exc:
            # Sent and never answered (a timeout, a dropped connection): whether it was billed is unknown.
            record_attempt(attempts, provider="openai", model=self.model_name, started_at=started_at, error=exc)
            IMAGE_USAGE.set(self._failed_usage(attempts, None))
            raise
        latency_ms = (time.monotonic() - started) * 1000
        request_id = reply.headers.get("x-request-id")
        if reply.status_code != 200:
            record_attempt(attempts, provider="openai", model=self.model_name, started_at=started_at,
                           error=f"HTTP {reply.status_code}: {reply.text[:300]}", error_kind="http",
                           http_status=reply.status_code, request_id=request_id)
            IMAGE_USAGE.set(self._failed_usage(attempts, request_id))
            self._fail(reply, request, latency_ms)
        body = reply.json()
        usage = body.get("usage") or {}
        token_usage = image_usage(usage, self.model_name, request_id)
        data = (body.get("data") or [{}])[0].get("b64_json")
        if not data:
            record_attempt(attempts, provider="openai", model=self.model_name, started_at=started_at,
                           usage=token_usage, error="no image in the reply", error_kind="invalid_reply",
                           http_status=200, request_id=request_id)
            IMAGE_USAGE.set({**self._usage_fields(usage, request_id), "attempts": attempts})
            raise RuntimeError(f"No image returned from {self.model_name}")
        record_attempt(attempts, provider="openai", model=self.model_name, started_at=started_at, usage=token_usage,
                       http_status=200, request_id=request_id)
        log_ai_call(stage=getattr(request, "stage", "image_generation"),
                    prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version, model=self.model_name,
                    latency_ms=latency_ms, status="success")
        IMAGE_MODEL_USED.set(self.model_name)
        IMAGE_USAGE.set({**self._usage_fields(usage, request_id), "attempts": attempts})
        logger.info(f"[OPENAI-IMAGE] drew {SIZES[request.aspect_ratio]} with {len(images)} pictures "
                    f"({usage.get('input_tokens')} in, {usage.get('output_tokens')} out)")
        return base64.b64decode(data)

    def _usage_fields(self, usage: dict[str, Any], request_id: str | None) -> dict[str, Any]:
        """``IMAGE_USAGE``: the model, the token counts the ledger prices, and the input split when the API gives it."""
        details = usage.get("input_tokens_details") or {}
        return {"model": self.model_name, "inputTokens": usage.get("input_tokens"),
                "outputTokens": usage.get("output_tokens"), "thoughtTokens": None, "requestId": request_id,
                "inputTextTokens": details.get("text_tokens"), "inputImageTokens": details.get("image_tokens"),
                "cachedInputTokens": details.get("cached_tokens")}

    def _failed_usage(self, attempts: list[dict[str, Any]], request_id: str | None) -> dict[str, Any]:
        return {"model": self.model_name, "inputTokens": None, "outputTokens": None, "thoughtTokens": None,
                "requestId": request_id, "inputTextTokens": None, "inputImageTokens": None,
                "cachedInputTokens": None, "attempts": attempts, "failed": True}

    def _fail(self, reply: httpx.Response, request: ImageGenerateRequest, latency_ms: float) -> None:
        try:
            error = (reply.json() or {}).get("error") or {}
        except ValueError:
            error = {"message": reply.text[:300]}
        code, message = str(error.get("code") or error.get("type") or reply.status_code), str(error.get("message") or "")
        log_ai_call(stage=getattr(request, "stage", "image_generation"),
                    prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version, model=self.model_name,
                    latency_ms=latency_ms, status="error")
        logger.error(f"[OPENAI-IMAGE] HTTP {reply.status_code} {code}: {message[:300]} "
                     f"(request {reply.headers.get('x-request-id')})")
        if code in ("moderation_blocked", "content_policy_violation") or "safety system" in message:
            raise ContentPolicyBlockedError(f"Content policy blocked the image ({code}). Try rewording the prompt.")
        if code in ("insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached"):
            raise RuntimeError("Quota exceeded. Please check your API usage.")  # never retried as a rate limit
        if reply.status_code == 429:
            raise RuntimeError("Rate limit exceeded. Please try again later.")
        if reply.status_code >= 500:
            raise RuntimeError("OpenAI image service error. Please try again later.")
        raise ValueError(f"The API rejected the request ({code}): {message[:200]}")


openai_image_provider = OpenAIImageProvider()


# 12-17 (owner: "ganti ke openAI khusus untuk generate image untuk keseluruhan step 1-7 hanya untuk alur text to video"):
# OpenAI drew only the text-to-video flow's pictures. 12-17 migration (owner's newer brief: backgrounds, thumbnails and
# image tools move too): each picture now names its task (``app.core.model_routing``: keyframe_image,
# character_sheet_image, location_image, prop_image, background_image, thumbnail_image, final_asset_image) and goes where
# the task routes. ``draw_flow`` still counts: a job a page submits for another flow (``text_to_video`` False, e.g. the
# Prop Designer tool) keeps Gemini, as before.
TEXT_TO_VIDEO = "text_to_video"
DEFAULT_TASK = "final_asset_image"
_PROVIDERS_BY_MODEL: dict[str, OpenAIImageProvider] = {}


def drawing_provider(text_to_video: bool = True, task: str = DEFAULT_TASK) -> str:
    """Who draws a picture of ``task``: "openai", "seedream" or "gemini" (always Gemini outside the text-to-video flow,
    ``text_to_video`` False): ``<TASK>_PROVIDER``, then a non-"auto" ``image_draw_provider``, then
    ``ai_default_provider`` ("auto": OpenAI when its key is set, else Gemini; never Seedream)."""
    if not text_to_video:
        return "gemini"
    from app.core.model_routing import route_for

    return route_for(task, settings=get_settings()).provider


def draws_with_openai(text_to_video: bool = True, task: str = DEFAULT_TASK) -> bool:
    return drawing_provider(text_to_video, task) == "openai"


def draw_provider(default: ImageProvider, text_to_video: bool = True, task: str = DEFAULT_TASK) -> ImageProvider:
    """The provider a picture of ``task`` is drawn with: OpenAI or Seedream (with the task's model) when the route says
    so, else ``default`` (the caller's Gemini provider, so a test's stand-in stays in place)."""
    drawer = drawing_provider(text_to_video, task)
    if drawer == "gemini":
        return default
    from app.core.model_routing import route_for

    model = route_for(task, settings=get_settings()).model
    if drawer == "seedream":
        from app.providers.image.seedream import SeedreamImageProvider, seedream_image_provider

        return seedream_image_provider if model == seedream_image_provider.model_name else SeedreamImageProvider(model)
    if model == OPENAI_IMAGE_MODEL:
        return openai_image_provider
    if model not in _PROVIDERS_BY_MODEL:
        _PROVIDERS_BY_MODEL[model] = OpenAIImageProvider(model)
    return _PROVIDERS_BY_MODEL[model]


def draw_provider_id(default: str = "gemini", text_to_video: bool = True, task: str = DEFAULT_TASK) -> str:
    """The ledger's provider id for a flat-priced picture: "openai" or "seedream" when it draws, else ``default``."""
    drawer = drawing_provider(text_to_video, task)
    return default if drawer == "gemini" else drawer


def drawn_cost() -> float:
    """What the last picture drawn in this task cost (the provider's own usage), for a job booked by type."""
    from app.workers.handlers.rc3_calls import image_call

    return image_call()["costUsd"]

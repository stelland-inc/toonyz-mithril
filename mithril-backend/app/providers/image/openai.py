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


def _extension(mime: str) -> str:
    return {"image/jpeg": "jpg", "image/webp": "webp"}.get(mime, "png")


class OpenAIImageProvider(ImageProvider):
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
        return OPENAI_IMAGE_MODEL

    def get_constraints(self) -> ImageProviderConstraints:
        # the same limits as Gemini, so every request is composed exactly as before
        return GEMINI_IMAGE_CONSTRAINTS

    async def generate_image(self, request: ImageGenerateRequest, api_key: str) -> bytes:
        """One picture. ``api_key`` is the caller's Gemini key and is not used: the OpenAI key is the setting's."""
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
        latency_ms = (time.monotonic() - started) * 1000
        if reply.status_code != 200:
            self._fail(reply, request, latency_ms)
        body = reply.json()
        data = (body.get("data") or [{}])[0].get("b64_json")
        if not data:
            raise RuntimeError(f"No image returned from {self.model_name}")
        usage = body.get("usage") or {}
        log_ai_call(stage=getattr(request, "stage", "image_generation"),
                    prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version, model=self.model_name,
                    latency_ms=latency_ms, status="success")
        IMAGE_MODEL_USED.set(self.model_name)
        IMAGE_USAGE.set({"model": self.model_name, "inputTokens": usage.get("input_tokens"),
                         "outputTokens": usage.get("output_tokens"), "thoughtTokens": None,
                         "requestId": reply.headers.get("x-request-id")})
        logger.info(f"[OPENAI-IMAGE] drew {SIZES[request.aspect_ratio]} with {len(images)} pictures "
                    f"({usage.get('input_tokens')} in, {usage.get('output_tokens')} out)")
        return base64.b64decode(data)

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
# OpenAI draws only the text-to-video flow's pictures (the RC3 Steps 1-7: sheets, places, props, states, views, keyframes).
# Every other tool keeps Gemini. A job a page submits for that flow carries ``draw_flow`` = TEXT_TO_VIDEO.
TEXT_TO_VIDEO = "text_to_video"


def draws_with_openai(text_to_video: bool = True) -> bool:
    """Whether OpenAI draws a picture of the text-to-video flow (``text_to_video``; never for any other flow):
    ``image_draw_provider`` "openai" (always) or "gemini" (never); anything else ("auto", the default) draws with OpenAI
    when its key is set, so a server without the key keeps drawing with Gemini."""
    if not text_to_video:
        return False
    settings = get_settings()
    choice = (settings.image_draw_provider or "").strip().lower()
    if choice in ("openai", "gemini"):
        return choice == "openai"
    return bool(settings.openai_api_key)


def draw_provider(default: ImageProvider, text_to_video: bool = True) -> ImageProvider:
    """The provider a picture is drawn with: OpenAI when it draws (``draws_with_openai``), else ``default`` (the
    caller's Gemini provider, so a test's stand-in stays in place). Only the text-to-video flow's modules call it."""
    return openai_image_provider if draws_with_openai(text_to_video) else default


def draw_provider_id(default: str = "gemini", text_to_video: bool = True) -> str:
    """The ledger's provider id for a flat-priced picture: "openai" when OpenAI draws, else ``default``."""
    return "openai" if draws_with_openai(text_to_video) else default


def drawn_cost() -> float:
    """What the last picture drawn in this task cost (the provider's own usage), for a job booked by type."""
    from app.workers.handlers.rc3_calls import image_call

    return image_call()["costUsd"]

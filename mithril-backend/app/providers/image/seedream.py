"""Seedream 4.5 and 5.5 image provider (BytePlus ModelArk, #1200).

Draws when the picture task's route says "seedream". The request is the one the OpenAI provider sends (``layout``): one
prompt and an ordered list of pictures. Seedream 4.5 needs at least 3,686,400 pixels, so it draws large and the picture
is shrunk and cropped to our usual size, saved as PNG. 5.5 is asked at the largest usual shape in its cheapest price tier.

One attempt, no retry here. Booked per picture, not per token.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import time
from typing import Any

import httpx
from PIL import Image, ImageOps

from app.config import get_settings
from app.core.errors import ContentPolicyBlockedError, VideoJobError
from app.core.image_models import SEEDREAM_5_5_IMAGE_MODEL, SEEDREAM_IMAGE_MODEL
from app.core.rate_limiter import distributed_rate_limit
from app.prompts.image import ACTIVE_IMAGE_PROMPT
from app.providers.image.base import ImageGenerateRequest, ImageProvider, ImageProviderConstraints
from app.providers.image.gemini import GEMINI_IMAGE_CONSTRAINTS, IMAGE_MODEL_USED, IMAGE_USAGE
from app.providers.image.openai import layout
from app.providers.llm.base import Usage, now_iso, record_attempt
from app.services.gemini import log_ai_call

logger = logging.getLogger(__name__)

API = "https://ark.ap-southeast.bytepluses.com/api/v3/images/generations"
# aspect ratio -> (the size asked for, the size we keep)
SIZES = {"16:9": ("2560x1440", (1376, 768)), "9:16": ("1440x2560", (768, 1376)), "1:1": ("1920x1920", (1024, 1024))}
# 5.5: $0.02 up to 2,601,123 pixels, $0.035 above
SIZES_5_5 = {"16:9": "2048x1152", "9:16": "1152x2048", "1:1": "1536x1536"}
MAX_INPUT_PICTURES = {SEEDREAM_IMAGE_MODEL: 14, SEEDREAM_5_5_IMAGE_MODEL: 10}
TIMEOUT_SECONDS = 600.0
_SEMAPHORE = asyncio.Semaphore(4)


def _shrink(encoded: str, size: tuple[int, int]) -> bytes:
    out = io.BytesIO()
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as picture:
        ImageOps.fit(picture.convert("RGB"), size, Image.Resampling.LANCZOS).save(out, "PNG")
    return out.getvalue()


def _failure(status: int, code: str, message: str) -> Exception:
    """The exception for a refusal. A ``VideoJobError`` is never retried; else the wording decides (``classify_exception``)."""
    if "SensitiveContentDetected" in code or "RiskDetection" in code:
        return ContentPolicyBlockedError(f"Content policy blocked the image ({code}). Try rewording the prompt.")
    if code.startswith("QuotaExceeded") or code in ("AccountOverdueError", "SetLimitExceeded"):
        return RuntimeError(f"Quota exceeded ({code}). Please check your API usage.")  # never retried as a rate limit
    if code == "ModelNotOpen":
        return VideoJobError.invalid_request("Seedream is not activated on the BytePlus account (ModelNotOpen).")
    if status == 429:
        return RuntimeError("Rate limit exceeded. Please try again later.")
    if status >= 500:
        return RuntimeError("Seedream image service error. Please try again later.")
    rejected = f"The API rejected the request ({code}): {message[:200]}"
    return VideoJobError.invalid_request(rejected) if 400 <= status < 500 else ValueError(rejected)


class SeedreamImageProvider(ImageProvider):
    def __init__(self, model: str | None = None) -> None:
        self._model = model or SEEDREAM_IMAGE_MODEL

    @property
    def id(self) -> str:
        return "seedream"

    @property
    def name(self) -> str:
        return "Seedream image"

    @property
    def description(self) -> str:
        return "BytePlus Seedream, with the same pictures and labels the Gemini provider sends"

    @property
    def model_name(self) -> str:
        return self._model

    def get_constraints(self) -> ImageProviderConstraints:
        return GEMINI_IMAGE_CONSTRAINTS

    def validate_request(self, request: ImageGenerateRequest) -> str | None:
        """Also refuses more pictures than the model takes: style, identity and edit pictures count beside the references."""
        problem = super().validate_request(request)
        if problem:
            return problem
        count, most = len(layout(request)[1]), MAX_INPUT_PICTURES.get(self.model_name, 10)
        return f"Too many input pictures for {self.model_name} ({count}, max {most})" if count > most else None

    async def generate_image(self, request: ImageGenerateRequest, api_key: str) -> bytes:
        """One picture. ``api_key`` is the caller's Gemini key and is not used: the Ark key is the setting's."""
        IMAGE_MODEL_USED.set(None)
        IMAGE_USAGE.set(None)
        problem = self.validate_request(request)
        if problem:
            raise ValueError(problem)
        key = get_settings().ark_api_key
        if not key:
            raise RuntimeError("ARK_API_KEY is not set: Seedream cannot draw.")
        prompt, images = layout(request)
        asked, kept = SIZES[request.aspect_ratio]
        body: dict[str, Any] = {"model": self.model_name, "prompt": prompt, "size": asked,
                                "response_format": "b64_json", "watermark": False}
        if self.model_name == SEEDREAM_5_5_IMAGE_MODEL:
            # its default background, "auto", can come back transparent
            asked = body["size"] = SIZES_5_5[request.aspect_ratio]
            body["background"] = "opaque"
        started = time.monotonic()
        started_at = now_iso()
        attempts: list[dict[str, Any]] = []
        request_id = None

        def failed(**detail: Any) -> None:
            record_attempt(attempts, provider="seedream", model=self.model_name, started_at=started_at,
                           request_id=request_id, **detail)
            IMAGE_USAGE.set({**self._usage_fields(request_id, attempts), "failed": True})
            log_ai_call(stage=request.stage, prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version,
                        model=self.model_name, latency_ms=(time.monotonic() - started) * 1000, status="error")

        try:
            async with distributed_rate_limit("seedream_image"), _SEMAPHORE:
                if images:  # encoded only once a slot is free: a waiting draw holds no second copy
                    body["image"] = [f"data:{mime.lower()};base64,{base64.b64encode(data).decode()}" for data, mime in images]
                async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                    reply = await client.post(API, headers={"Authorization": f"Bearer {key}"}, json=body)
        except Exception as exc:
            # Sent and never answered: whether it was billed is unknown.
            failed(error=exc)
            raise
        request_id = reply.headers.get("x-request-id")
        try:
            answer = reply.json() or {}
        except ValueError:
            answer = {}
        first = (answer.get("data") or [{}])[0]
        # a refusal of the request, or of the one picture inside a 200 reply
        error = answer.get("error") or first.get("error")
        if reply.status_code != 200 or error:
            error = error or {"message": reply.text[:300]}
            code, message = str(error.get("code") or reply.status_code), str(error.get("message") or "")
            logger.error(f"[SEEDREAM-IMAGE] HTTP {reply.status_code} {code}: {message[:300]} (request {request_id})")
            failed(error=f"HTTP {reply.status_code} {code}: {message[:300]}", error_kind="http",
                   http_status=reply.status_code)
            raise _failure(reply.status_code, code, message)
        data = first.get("b64_json")
        if not data:
            failed(error="no image in the reply", error_kind="invalid_reply", http_status=200)
            raise RuntimeError(f"No image returned from {self.model_name}")
        record_attempt(attempts, provider="seedream", model=self.model_name, started_at=started_at,
                       usage=Usage(0, 0, 0, provider="seedream", model=self.model_name, request_id=request_id),
                       http_status=200, request_id=request_id)
        log_ai_call(stage=request.stage, prompt_version=request.prompt_version or ACTIVE_IMAGE_PROMPT.version,
                    model=self.model_name, latency_ms=(time.monotonic() - started) * 1000, status="success")
        IMAGE_MODEL_USED.set(self.model_name)
        IMAGE_USAGE.set({**self._usage_fields(request_id, attempts), "inputImages": len(images)})
        logger.info(f"[SEEDREAM-IMAGE] drew {asked} with {len(images)} pictures, kept {kept[0]}x{kept[1]}")
        return await asyncio.to_thread(_shrink, data, kept)

    def _usage_fields(self, request_id: str | None, attempts: list[dict[str, Any]]) -> dict[str, Any]:
        # no token counts: the price is per picture (5.5: input pictures too, ``inputImages``)
        return {"model": self.model_name, "inputTokens": None, "outputTokens": None, "thoughtTokens": None,
                "requestId": request_id, "attempts": attempts}

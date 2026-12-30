"""HappyWan (Alibaba Model Studio, DashScope API, Singapore) video generation provider (#1216).

https://www.alibabacloud.com/help/en/model-studio/happywan-video-generation-api-reference
"""

import asyncio
import logging
from typing import Any

import httpx

from app.config import get_settings
from app.core.reference_binding import ordered_references
from app.models.provider import (
    PollingConfig,
    ProviderConstraints,
    VideoStatusResult,
    VideoSubmitRequest,
    VideoSubmitResult,
)
from app.providers.base import VideoProvider

logger = logging.getLogger(__name__)

# shortcut: Alibaba publishes no submit rate or concurrency limit; 3 as for Seedance until the account's is known.
_SEMAPHORE = asyncio.Semaphore(3)

HAPPYWAN_MODEL = "happywan"  # not happywan-prime: $0.14 per second against $0.10
RESOLUTION = "720P"  # the API's default is 1080P
EXACT_DURATION_MIN = 2
EXACT_DURATION_MAX = 45

HAPPYWAN_CONSTRAINTS = ProviderConstraints(
    durations=[5, 8, 10, 12, 15],
    sizes={"16:9": "1280x720", "9:16": "720x1280"},
    polling=PollingConfig(interval_ms=10000, max_attempts=150),
    supports_image_to_video=True,
)

# Error codes that are a content block (error-code page, read 2026-12-30). The message says "content policy" so the
# clip handler and the durable runtime read it as a refusal, never as something to send again.
_BLOCKED_CODES = (
    "datainspectionfailed", "data_inspection_failed", "ipinfringementsuspect", "customroleblocked", "faqruleblocked",
)
_STATUSES = {
    "PENDING": "pending",
    "RUNNING": "running",
    "SUCCEEDED": "completed",
    "FAILED": "failed",
    "CANCELED": "failed",
    "UNKNOWN": "failed",  # the task is over 24 h old, or does not exist
}


def _base_url() -> str:
    workspace = get_settings().dashscope_workspace_id.strip()
    if not workspace:
        raise ValueError("HappyWan needs DASHSCOPE_WORKSPACE_ID")
    return f"https://{workspace}.ap-southeast-1.maas.aliyuncs.com/api/v1"


def _error_text(body: dict[str, Any], fallback: str) -> str:
    code = str(body.get("code") or "")
    message = str(body.get("message") or fallback)
    if code.lower() in _BLOCKED_CODES:
        return f"HappyWan content policy refused it ({code}): {message}"
    return f"{code}: {message}" if code else message


def _body(response: httpx.Response, doing: str) -> dict[str, Any]:
    """The answer's JSON, or an exception that says the status, so the caller can tell what is worth asking again."""
    if response.status_code == 429:
        raise Exception("Rate limit exceeded. Please try again later.")
    try:
        body = response.json()
    except ValueError:
        body = None
    if not response.is_success or not isinstance(body, dict):
        logger.error(f"[happywan] {doing} error {response.status_code}: {response.text[:300]}")
        text = _error_text(body if isinstance(body, dict) else {}, "no readable answer")
        raise Exception(f"HappyWan {doing} failed: status {response.status_code}: {text}")
    return body


class HappyWanProvider(VideoProvider):
    """Alibaba HappyWan video generation."""

    @property
    def id(self) -> str:
        return "happywan"

    @property
    def name(self) -> str:
        return "HappyWan"

    @property
    def description(self) -> str:
        return "Alibaba HappyWan video generation model"

    @property
    def model_name(self) -> str:
        return HAPPYWAN_MODEL

    def get_constraints(self) -> ProviderConstraints:
        return HAPPYWAN_CONSTRAINTS

    async def submit_job(self, request: VideoSubmitRequest, api_key: str) -> VideoSubmitResult:
        validation_error = self.validate_request(request)
        if validation_error:
            raise ValueError(validation_error)
        url = f"{_base_url()}/services/aigc/video-generation/video-synthesis"
        duration = (
            request.duration
            if request.exact_duration and EXACT_DURATION_MIN <= request.duration <= EXACT_DURATION_MAX
            else self.map_duration(request.duration)
        )
        audio_urls = request.reference_audio_urls or (
            [request.reference_audio_url] if request.reference_audio_url else []
        )
        if not request.send_reference_audio:
            audio_urls = []
        if audio_urls and not request.generate_audio:
            raise ValueError("HappyWan reference audio requires generate_audio=True")

        media: list[dict[str, str]] = []
        if request.bind_frames:
            if not request.image_url:
                raise ValueError("HappyWan first-frame mode needs image_url")
            if request.reference_image_urls or request.reference_video_url or request.send_reference_audio:
                raise ValueError("HappyWan first-frame mode cannot carry reference images, video or audio")
            media.append({"type": "first_frame", "url": request.image_url})
            if request.image_end_url:
                media.append({"type": "last_frame", "url": request.image_end_url})
        else:
            if request.reference_video_url:
                media.append({"type": "reference_video", "url": request.reference_video_url})
            # The same order and limit of 9 as Seedance, so "Image N" in the prompt means the same picture.
            media.extend(
                {"type": "reference_image", "url": ref.url}
                for ref in ordered_references(
                    request.image_url, request.image_end_url, request.reference_image_urls
                )
            )
            media.extend({"type": "reference_audio", "url": audio} for audio in audio_urls)

        payload = {
            "model": request.model_override or HAPPYWAN_MODEL,
            "input": {"prompt": request.prompt, **({"media": media} if media else {})},
            "parameters": {
                "reference_task_type": "reference" if media and not request.bind_frames else "auto",
                "resolution": RESOLUTION,
                "ratio": request.aspect_ratio,
                "duration": duration,
                "audio": request.generate_audio,  # on by default at the API, so always sent
                "watermark": False,
                **({"return_last_frame": True} if request.return_last_frame else {}),
            },
        }
        logger.info(f"[happywan] Submitting job — duration={duration}s, ratio={request.aspect_ratio}, media={len(media)}")
        async with _SEMAPHORE:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_key}", "X-DashScope-Async": "enable"},
                    json=payload,
                )
        body = _body(response, "submit")
        task_id = (body.get("output") or {}).get("task_id")
        if not task_id:
            raise Exception(f"No task ID returned from HappyWan: {_error_text(body, str(body))}")
        logger.info(f"[happywan] Job submitted: {task_id}")
        return VideoSubmitResult(job_id=task_id, status="pending")

    async def _task(self, job_id: str, api_key: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{_base_url()}/tasks/{job_id}", headers={"Authorization": f"Bearer {api_key}"}
            )
        return _body(response, "status check").get("output") or {}

    async def check_status(self, job_id: str, api_key: str) -> VideoStatusResult:
        output = await self._task(job_id, api_key)
        task_status = output.get("task_status", "")
        result = VideoStatusResult(job_id=job_id, status=_STATUSES.get(task_status, "pending"))
        logger.info(f"[happywan] Task {job_id} status: {task_status} → {result.status}")
        if result.status == "completed" and isinstance(output.get("last_frame_url"), str):
            result.last_frame_url = output["last_frame_url"]
        if result.status == "failed":
            result.error = _error_text(output, f"Video generation failed ({task_status})")
            logger.error(f"[happywan] Task failed: {result.error}")
        return result

    async def download_video(self, job_id: str, api_key: str) -> bytes:
        video_url = (await self._task(job_id, api_key)).get("video_url")
        if not video_url:
            raise Exception("No video URL found in completed HappyWan task")
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            response = await client.get(video_url)
        if not response.is_success:
            raise Exception(f"Failed to download HappyWan video: status {response.status_code}")
        logger.info(f"[happywan] Video downloaded, size: {len(response.content)} bytes")
        return response.content

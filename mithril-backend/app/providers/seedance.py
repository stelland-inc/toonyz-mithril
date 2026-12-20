"""Seedance (ByteDance Ark) video generation provider."""

import asyncio
import logging

import httpx

from app.core.reference_binding import ordered_references
from app.models.provider import (
    PollingConfig,
    ProviderConstraints,
    VideoSubmitRequest,
    VideoSubmitResult,
    VideoStatusResult,
)
from app.providers.base import VideoProvider

logger = logging.getLogger(__name__)

_SEEDANCE_SEMAPHORE = asyncio.Semaphore(3)

SEEDANCE_API_BASE = "https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks"

SEEDANCE_CONSTRAINTS = ProviderConstraints(
    # 12/15 (#667) are multi-shot-only slots, gated upstream by shot_count —
    # never reachable from the plain tier/raw duration heuristic.
    durations=[5, 8, 10, 12, 15],
    sizes={
        "16:9": "1280x720",
        "9:16": "720x1280",
    },
    polling=PollingConfig(
        interval_ms=8000,
        max_attempts=150,
    ),
    supports_image_to_video=True,
)

SEEDANCE_MODEL = "dreamina-seedance-2-0-fast-260128"
# Seedance 2.0 takes any whole second in this range (ModelArk API reference, read 2026-11-13).
EXACT_DURATION_MIN = 4
EXACT_DURATION_MAX = 15
SEEDANCE_MODEL_FULL = "dreamina-seedance-2-0-260128"


class SeedanceProvider(VideoProvider):
    """ByteDance Seedance video generation provider via Ark API."""

    @property
    def id(self) -> str:
        return "seedance"

    @property
    def name(self) -> str:
        return "Seedance"

    @property
    def description(self) -> str:
        return "ByteDance Seedance 2.0 Fast video generation model"

    @property
    def model_name(self) -> str:
        return SEEDANCE_MODEL

    def get_constraints(self) -> ProviderConstraints:
        return SEEDANCE_CONSTRAINTS

    async def submit_job(
        self,
        request: VideoSubmitRequest,
        api_key: str,
    ) -> VideoSubmitResult:
        """Submit video generation job to Seedance via Ark API."""
        validation_error = self.validate_request(request)
        if validation_error:
            raise ValueError(validation_error)

        duration = (
            request.duration
            if request.exact_duration and EXACT_DURATION_MIN <= request.duration <= EXACT_DURATION_MAX
            else self.map_duration(request.duration)
        )
        model = request.model_override or SEEDANCE_MODEL

        logger.info(f"[seedance] Submitting job — model={model}, duration={duration}s, ratio={request.aspect_ratio}")
        logger.info(f"[seedance] Has start image: {bool(request.image_url)}")
        logger.info(f"[seedance] Has end image: {bool(request.image_end_url)}")
        logger.info(f"[seedance] Has reference video: {bool(request.reference_video_url)}")

        # Build content array: text → reference_video → image_url → image_end_url
        #
        # Reference audio is sent only when the caller sets reference_audio_url —
        # see the block below the image references. Probed 2026-08-25/26 via
        # scripts/probe_seedance_reference_audio.py against
        # dreamina-seedance-2-0-fast-260128:
        #
        #   - an {"type": "audio_url", "role": "reference_audio"} item IS accepted
        #     (an earlier comment here claimed the r2v models reject it; wrong)
        #   - it cannot be the ONLY reference — alone it 400s with
        #     "reference_audio cannot be the only reference input"
        #   - with generate_audio=False it contributes nothing audible or visible
        #   - with generate_audio=True the clip SPEAKS the reference line, in a
        #     voice that is stable per reference speaker (across repeats, lines,
        #     lengths and frames) but is NOT the reference speaker and cannot be
        #     chosen
        #
        # The restyle path leaves reference_audio_url None, so it is unaffected:
        # "original" audio is muxed back during the assemble step, and "seedance"
        # audio mode generates its own audio via the generate_audio flag alone.
        content: list[dict] = [
            {"type": "text", "text": request.prompt},
        ]

        if request.bind_frames:
            # First-frame mode (first + last frame when an end image is set). It cannot be mixed
            # with the multi-reference mode, so references are refused rather than dropped.
            if not request.image_url:
                raise ValueError("Seedance first-frame mode needs image_url")
            if (
                request.reference_image_urls
                or request.reference_video_url
                or request.send_reference_audio
            ):
                raise ValueError(
                    "Seedance first-frame mode cannot carry reference images, video or audio"
                )
            content.append({
                "type": "image_url",
                "image_url": {"url": request.image_url},
                "role": "first_frame",
            })
            if request.image_end_url:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": request.image_end_url},
                    "role": "last_frame",
                })

        if request.reference_video_url and not request.bind_frames:
            content.append({
                "type": "video_url",
                "video_url": {"url": request.reference_video_url},
                "role": "reference_video",
            })

        # Start, end, then extra references (character sheets / uploaded images): up to 9
        # in total, duplicates skipped. The same function numbers the images for prompt
        # placeholders (#963), so the payload and "Image N" cannot disagree.
        for ref in (
            []
            if request.bind_frames
            else ordered_references(
                request.image_url, request.image_end_url, request.reference_image_urls
            )
        ):
            content.append({
                "type": "image_url",
                "image_url": {"url": ref.url},
                "role": "reference_image",
            })

        # Reference audio (#799). Gated on the explicit send_reference_audio
        # opt-in, NOT on reference_audio_url being set — restyle jobs populate
        # that field with the source clip's audio and must keep their existing
        # behaviour of carrying it without sending it.
        #
        # The API rejects an audio reference that stands alone —
        # "reference_audio cannot be the only reference input" — so we require a
        # companion image/video reference rather than letting the request 400.
        # Sending it without generate_audio is pointless: measured silent output
        # with no effect on the video, so we refuse that combination too.
        audio_urls = request.reference_audio_urls or (
            [request.reference_audio_url] if request.reference_audio_url else []
        )
        if request.send_reference_audio and audio_urls:
            has_companion = bool(
                request.image_url
                or request.image_end_url
                or request.reference_image_urls
                or request.reference_video_url
            )
            if not has_companion:
                raise ValueError(
                    "Seedance reference_audio requires a companion reference image "
                    "or video — it cannot be the only reference input"
                )
            if not request.generate_audio:
                raise ValueError(
                    "Seedance reference_audio requires generate_audio=True — "
                    "without it the reference produces no audio and no lip motion"
                )
            for audio_url in audio_urls:
                content.append({
                    "type": "audio_url",
                    "audio_url": {"url": audio_url},
                    "role": "reference_audio",
                })

        payload = {
            "model": model,
            "content": content,
            "ratio": request.aspect_ratio,
            "duration": duration,
            "watermark": False,
            "generate_audio": request.generate_audio,
        }
        if request.return_last_frame:
            payload["return_last_frame"] = True

        async with _SEEDANCE_SEMAPHORE:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(
                    SEEDANCE_API_BASE,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )

                if response.status_code == 429:
                    raise Exception("Rate limit exceeded. Please try again later.")

                if response.status_code == 402:
                    raise Exception("Quota exceeded. Please check your API usage.")

                response_data = response.json()

                if not response.is_success:
                    error_msg = (
                        response_data.get("error", {}).get("message")
                        or response_data.get("message")
                        or "Failed to create Seedance video job"
                    )
                    logger.error(f"[seedance] API error: {response_data}")
                    raise Exception(error_msg)

                task_id = response_data.get("id")
                if not task_id:
                    raise Exception(f"No task ID returned from Seedance API: {response_data}")

                logger.info(f"[seedance] Job submitted: {task_id}")
                return VideoSubmitResult(job_id=task_id, status="pending")

    async def check_status(
        self,
        job_id: str,
        api_key: str,
    ) -> VideoStatusResult:
        """Check the status of a Seedance video generation task."""
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{SEEDANCE_API_BASE}/{job_id}",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
            )

            if response.status_code == 404:
                raise Exception("Job not found. It may have expired.")
            if response.status_code >= 500:
                # Said with its status (a gateway's page is not JSON), so the caller can tell it is worth asking again.
                logger.error(f"[seedance] Status API error {response.status_code}: {response.text[:300]}")
                raise Exception(f"Failed to check Seedance job status: status {response.status_code}")

            response_data = response.json()

            if not response.is_success:
                error_msg = (
                    response_data.get("error", {}).get("message")
                    or response_data.get("message")
                    or "Failed to check Seedance job status"
                )
                logger.error(f"[seedance] Status API error: {response_data}")
                raise Exception(error_msg)

            ark_status = response_data.get("status", "")
            status = self._map_status(ark_status)

            logger.info(f"[seedance] Task {job_id} status: {ark_status} → {status}")

            result = VideoStatusResult(job_id=job_id, status=status)

            if status == "completed":
                result.total_tokens = (
                    response_data.get("usage", {}).get("total_tokens")
                )
                content = response_data.get("content")
                if isinstance(content, dict) and isinstance(content.get("last_frame_url"), str):
                    result.last_frame_url = content["last_frame_url"]

            if status == "failed":
                result.error = (
                    response_data.get("error", {}).get("message")
                    or response_data.get("message")
                    or "Video generation failed"
                )
                logger.error(f"[seedance] Task failed: {result.error}")

            return result

    async def download_video(
        self,
        job_id: str,
        api_key: str,
    ) -> bytes:
        """Download completed video from Seedance."""
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{SEEDANCE_API_BASE}/{job_id}",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
            )

            if not response.is_success:
                raise Exception(f"Failed to fetch Seedance task: status {response.status_code}")

            task_data = response.json()

        # Extract video URL from completed task response
        # Ark API returns video URLs in content[].video_url or output.videos[].url
        video_url = self._extract_video_url(task_data)
        if not video_url:
            logger.error(f"[seedance] No video URL in response: {task_data}")
            raise Exception("No video URL found in completed Seedance task")

        logger.info(f"[seedance] Downloading video from: {video_url}")

        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            video_response = await client.get(video_url)

            if not video_response.is_success:
                raise Exception(
                    f"Failed to download Seedance video: status {video_response.status_code}"
                )

            logger.info(f"[seedance] Video downloaded, size: {len(video_response.content)} bytes")
            return video_response.content

    def _map_status(self, ark_status: str) -> str:
        """Map Ark API task status to our standard status."""
        status_map = {
            "pending": "pending",
            "queued": "pending",
            "running": "running",
            "processing": "running",
            "in_progress": "running",
            "succeeded": "completed",
            "completed": "completed",
            "failed": "failed",
            "cancelled": "failed",
        }
        return status_map.get(ark_status, "pending")

    def _extract_video_url(self, task_data: dict) -> str | None:
        """Extract video download URL from Ark task response.

        Handles two shapes:
        - Dict content: {"content": {"video_url": "https://..."}, ...}
        - List content (ref-to-video): {"content": [{"type": "video_url", "video_url": {"url": "https://..."}}, ...], ...}
        """
        content = task_data.get("content")
        if isinstance(content, dict):
            url = content.get("video_url")
            if url:
                return url

        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "video_url":
                    nested = item.get("video_url", {})
                    if isinstance(nested, dict):
                        url = nested.get("url")
                        if url:
                            return url

        # Fallback: top-level video_url
        if task_data.get("video_url"):
            return task_data["video_url"]

        return None


seedance_provider = SeedanceProvider()

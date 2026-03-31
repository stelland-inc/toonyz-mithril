"""Meshy API client for 3D character generation and rigging."""

import logging

import httpx

from app.core.errors import VideoJobError

logger = logging.getLogger(__name__)

MESHY_BASE = "https://api.meshy.ai/openapi/v1"
_TIMEOUT = 30.0


async def submit_image_to_3d(image_url: str, api_key: str) -> str:
    """
    Submit an image-to-3D generation job to Meshy.

    Args:
        image_url: CloudFront/S3 URL of the source character image
        api_key: Meshy API key

    Returns:
        task_id string
    """
    payload = {
        "image_url": image_url,
        "ai_model": "meshy-6",
        "model_type": "standard",
        "topology": "quad",
        "target_polycount": 25000,
        "enable_pbr": True,
        "should_texture": True,
        "should_remesh": True,
        "symmetry_mode": "auto",
        "pose_mode": "t-pose",
        "output_format": ["glb"],
    }

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        try:
            response = await client.post(
                f"{MESHY_BASE}/image-to-3d",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"[MESHY] image-to-3d submit failed: {e.response.status_code} {e.response.text}")
            raise VideoJobError.provider_error(
                f"Meshy image-to-3d submission failed: {e.response.status_code}"
            )
        except httpx.RequestError as e:
            logger.error(f"[MESHY] image-to-3d request error: {e}")
            raise VideoJobError.provider_error(f"Meshy request error: {e}")

    data = response.json()
    task_id = data.get("result")
    if not task_id:
        raise VideoJobError.provider_error("Meshy did not return a task_id")

    logger.info(f"[MESHY] image-to-3d submitted, task_id={task_id}")
    return task_id


async def poll_image_to_3d(task_id: str, api_key: str) -> dict:
    """
    Poll the status of a Meshy image-to-3D task.

    Args:
        task_id: Meshy task ID
        api_key: Meshy API key

    Returns:
        dict with keys: status, progress, model_urls (when SUCCEEDED)
    """
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        try:
            response = await client.get(
                f"{MESHY_BASE}/image-to-3d/{task_id}",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"[MESHY] image-to-3d poll failed: {e.response.status_code}")
            raise VideoJobError.provider_error(
                f"Meshy poll failed: {e.response.status_code}"
            )
        except httpx.RequestError as e:
            raise VideoJobError.provider_error(f"Meshy request error: {e}")

    return response.json()


async def submit_rigging(
    model_url: str,
    api_key: str,
    height_meters: float = 1.65,
) -> str:
    """
    Submit a rigging job to Meshy.

    Args:
        model_url: Meshy-hosted GLB URL from the generation step
        api_key: Meshy API key
        height_meters: Character height in meters

    Returns:
        rigging task_id string
    """
    payload = {
        "model_url": model_url,
        "height_meters": height_meters,
    }

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        try:
            response = await client.post(
                f"{MESHY_BASE}/rigging",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"[MESHY] rigging submit failed: {e.response.status_code} {e.response.text}")
            raise VideoJobError.provider_error(
                f"Meshy rigging submission failed: {e.response.status_code}"
            )
        except httpx.RequestError as e:
            raise VideoJobError.provider_error(f"Meshy request error: {e}")

    data = response.json()
    task_id = data.get("result")
    if not task_id:
        raise VideoJobError.provider_error("Meshy did not return a rigging task_id")

    logger.info(f"[MESHY] rigging submitted, task_id={task_id}")
    return task_id


async def poll_rigging(task_id: str, api_key: str) -> dict:
    """
    Poll the status of a Meshy rigging task.

    Args:
        task_id: Meshy rigging task ID
        api_key: Meshy API key

    Returns:
        dict with keys: status, model_url, animations (when SUCCEEDED)
    """
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        try:
            response = await client.get(
                f"{MESHY_BASE}/rigging/{task_id}",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"[MESHY] rigging poll failed: {e.response.status_code}")
            raise VideoJobError.provider_error(
                f"Meshy rigging poll failed: {e.response.status_code}"
            )
        except httpx.RequestError as e:
            raise VideoJobError.provider_error(f"Meshy request error: {e}")

    return response.json()


async def download_glb(url: str) -> bytes:
    """
    Download a GLB file from Meshy's CDN.

    Args:
        url: URL of the GLB to download

    Returns:
        GLB file bytes
    """
    async with httpx.AsyncClient(timeout=120.0) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise VideoJobError.provider_error(
                f"Failed to download GLB from Meshy: {e.response.status_code}"
            )
        except httpx.RequestError as e:
            raise VideoJobError.provider_error(f"GLB download request error: {e}")

    return response.content

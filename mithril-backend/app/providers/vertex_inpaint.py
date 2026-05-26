"""Vertex AI Veo 2.0 video inpainting provider (object insertion)."""

import asyncio
import datetime
import logging

import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from app.services.firestore import _parse_service_account

logger = logging.getLogger(__name__)

VERTEX_MODEL = "veo-2.0-generate-001"
# VERTEX_MODEL = "veo-3.1-generate-001"
VERTEX_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

# Limit concurrent Vertex AI calls to avoid quota errors
_VERTEX_SEMAPHORE = asyncio.Semaphore(2)

# Polling config: 10s interval, max 90 attempts (~15 min)
POLL_INTERVAL_SECONDS = 10
POLL_MAX_ATTEMPTS = 90


def _get_credentials(service_account_json: str) -> service_account.Credentials:
    """Build refreshed service account credentials."""
    info = _parse_service_account(service_account_json)
    creds = service_account.Credentials.from_service_account_info(info, scopes=VERTEX_SCOPES)
    creds.refresh(Request())
    return creds


async def _get_access_token(service_account_json: str) -> str:
    """Get a fresh OAuth2 access token (runs sync refresh in thread pool)."""
    creds = await asyncio.to_thread(_get_credentials, service_account_json)
    return creds.token


async def submit_inpaint_job(
    *,
    project_id: str,
    location: str,
    service_account_json: str,
    output_bucket: str,
    job_id: str,
    video_gcs_uri: str,
    mask_gcs_uri: str,
    prompt: str,
    aspect_ratio: str = "16:9",
    negative_prompt: str | None = None,
) -> str:
    """
    Submit a video inpainting job to Vertex AI predictLongRunning.

    Returns the operation name (used as provider_job_id).
    """
    access_token = await _get_access_token(service_account_json)

    endpoint = (
        f"https://{location}-aiplatform.googleapis.com/v1"
        f"/projects/{project_id}/locations/{location}"
        f"/publishers/google/models/{VERTEX_MODEL}:predictLongRunning"
    )

    output_uri = f"gs://{output_bucket}/video-inpaint/{job_id}/"

    payload: dict = {
        "instances": [
            {
                "prompt": prompt,
                "mask": {
                    "gcsUri": mask_gcs_uri,
                    "mimeType": "image/png",
                    "maskMode": "insert",
                },
                "video": {
                    "gcsUri": video_gcs_uri,
                    "mimeType": "video/mp4",
                },
            }
        ],
        "parameters": {
            "storageUri": output_uri,
            "sampleCount": 1,
            "aspectRatio": aspect_ratio,
            "personGeneration": "allow_adult",
        },
    }

    if negative_prompt:
        payload["parameters"]["negativePrompt"] = negative_prompt

    logger.info(f"[vertex_inpaint] Submitting job {job_id} to Vertex AI")
    logger.info(f"[vertex_inpaint] Video: {video_gcs_uri}")
    logger.info(f"[vertex_inpaint] Mask: {mask_gcs_uri}")
    logger.info(f"[vertex_inpaint] Output: {output_uri}")

    async with _VERTEX_SEMAPHORE:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                endpoint,
                json=payload,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
            )

    if not response.is_success:
        try:
            error_data = response.json()
            error_msg = error_data.get("error", {}).get("message") or f"HTTP {response.status_code}"
        except Exception:
            error_msg = f"HTTP {response.status_code}: {response.text[:200]}"
        raise Exception(f"Vertex AI submit failed: {error_msg}")

    data = response.json()
    operation_name = data.get("name")
    if not operation_name:
        raise Exception(f"No operation name in Vertex AI response: {data}")

    logger.info(f"[vertex_inpaint] Job {job_id} submitted, operation: {operation_name}")
    return operation_name


async def poll_inpaint_job(
    *,
    project_id: str,
    location: str,
    service_account_json: str,
    operation_name: str,
) -> dict:
    """
    Poll Vertex AI for inpainting job completion via fetchPredictOperation.

    Returns dict with:
      - done: bool
      - videos: list of {gcsUri, mimeType}
      - error: str | None
    """
    # Parse model ID from operation name
    # Format: projects/{p}/locations/{l}/publishers/google/models/{model}/operations/{id}
    parts = operation_name.split("/")
    try:
        model_idx = parts.index("models")
        model = parts[model_idx + 1]
    except (ValueError, IndexError):
        raise ValueError(f"Cannot parse model from operation name: {operation_name}")

    access_token = await _get_access_token(service_account_json)

    endpoint = (
        f"https://{location}-aiplatform.googleapis.com/v1"
        f"/projects/{project_id}/locations/{location}"
        f"/publishers/google/models/{model}:fetchPredictOperation"
    )

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            endpoint,
            json={"operationName": operation_name},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
        )

    if not response.is_success:
        try:
            error_data = response.json()
            error_msg = error_data.get("error", {}).get("message") or f"HTTP {response.status_code}"
        except Exception:
            error_msg = f"HTTP {response.status_code}"
        raise Exception(f"Vertex AI poll failed: {error_msg}")

    data = response.json()

    if not data.get("done"):
        return {"done": False, "videos": [], "error": None}

    if data.get("error"):
        return {
            "done": True,
            "videos": [],
            "error": data["error"].get("message", "Vertex AI returned an error"),
        }

    videos = data.get("response", {}).get("videos", [])
    return {"done": True, "videos": videos, "error": None}


async def download_video_from_gcs(
    *,
    gcs_uri: str,
    service_account_json: str,
    project_id: str,
) -> bytes:
    """
    Download a video file from a GCS URI using service account credentials.

    gcs_uri format: gs://bucket-name/path/to/file.mp4
    """
    from google.cloud import storage as gcs_storage

    if not gcs_uri.startswith("gs://"):
        raise ValueError(f"Invalid GCS URI: {gcs_uri}")

    without_scheme = gcs_uri[5:]
    bucket_name, blob_path = without_scheme.split("/", 1)

    info = _parse_service_account(service_account_json)
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=VERTEX_SCOPES
    )

    def _download() -> bytes:
        client = gcs_storage.Client(credentials=credentials, project=project_id)
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_path)
        return blob.download_as_bytes()

    video_bytes = await asyncio.to_thread(_download)
    logger.info(f"[vertex_inpaint] Downloaded {len(video_bytes)} bytes from {gcs_uri}")
    return video_bytes


async def download_video_from_url(url: str) -> bytes:
    """Download a video from an HTTP/HTTPS URL (e.g. CloudFront/S3)."""
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
        response = await client.get(url)
    if not response.is_success:
        raise Exception(f"Failed to download video from URL (HTTP {response.status_code}): {url}")
    logger.info(f"[vertex_inpaint] Downloaded {len(response.content)} bytes from {url}")
    return response.content


async def upload_bytes_to_gcs(
    *,
    data: bytes,
    bucket: str,
    blob_name: str,
    content_type: str,
    service_account_json: str,
) -> str:
    """Upload raw bytes to GCS via the JSON API. Returns gs:// URI."""
    import urllib.parse

    access_token = await _get_access_token(service_account_json)
    encoded_name = urllib.parse.quote(blob_name, safe="")
    url = f"https://storage.googleapis.com/upload/storage/v1/b/{bucket}/o?uploadType=media&name={encoded_name}"

    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            url,
            content=data,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": content_type,
            },
        )

    if not response.is_success:
        raise Exception(f"GCS upload failed: {response.status_code} {response.text[:200]}")

    logger.info(f"[vertex_inpaint] Uploaded {len(data)} bytes to gs://{bucket}/{blob_name}")
    return f"gs://{bucket}/{blob_name}"


async def generate_signed_upload_url(
    *,
    bucket_name: str,
    blob_name: str,
    content_type: str,
    service_account_json: str,
    project_id: str,
    expiration_minutes: int = 15,
) -> tuple[str, str]:
    """
    Generate a GCS signed URL (v4 PUT) for direct browser upload.

    Returns (signed_url, gcs_uri).
    """
    from google.cloud import storage as gcs_storage

    info = _parse_service_account(service_account_json)
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=VERTEX_SCOPES
    )

    def _generate() -> str:
        client = gcs_storage.Client(credentials=credentials, project=project_id)
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_name)
        return blob.generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(minutes=expiration_minutes),
            method="PUT",
            content_type=content_type,
        )

    signed_url = await asyncio.to_thread(_generate)
    gcs_uri = f"gs://{bucket_name}/{blob_name}"
    return signed_url, gcs_uri

"""S3 service for video and story-splitter text storage operations."""

import asyncio
import ipaddress
import logging
import socket
from typing import Any, Literal
from urllib.parse import urlparse, unquote
import json

import boto3
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from app.config import get_settings

# Static hostnames always trusted (not configurable at runtime)
_STATIC_ALLOWED_HOSTNAMES = {
    "storage.googleapis.com",
    "firebasestorage.googleapis.com",
}


def _extract_hostname(value: str | None) -> str | None:
    """Extract normalized hostname from a raw hostname or URL-like value."""
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    parsed = urlparse(candidate)
    hostname = (parsed.hostname or "").strip().lower()
    return hostname or None


def _get_trusted_hostnames() -> set[str]:
    """
    Build trusted hostnames from static allowlist + configured storage/CDN domains.
    Uses specific configured hostnames rather than broad suffix matching to prevent
    SSRF to other tenants on shared domains (e.g. other AWS S3 buckets).
    """
    s = get_settings()
    hosts = set(_STATIC_ALLOWED_HOSTNAMES)

    # Specific CloudFront domain configured for this deployment
    if hostname := _extract_hostname(s.cloudfront_domain):
        hosts.add(hostname)

    # Derive S3 bucket hostnames from bucket names + region
    for bucket in filter(None, [s.videos_bucket, s.pictures_bucket]):
        hosts.add(f"{bucket}.s3.{s.aws_region}.amazonaws.com")
        hosts.add(f"{bucket}.s3.amazonaws.com")

    return hosts


def stored_key(url: str) -> str | None:
    """The key of a picture in the app's own buckets or CDN, or None. Whose it is, ``may_use_key`` says."""
    parsed = urlparse(url)
    own = _get_trusted_hostnames() - _STATIC_ALLOWED_HOSTNAMES
    if parsed.scheme != "https" or parsed.netloc.lower() not in own or parsed.query or parsed.fragment:
        return None
    return unquote(parsed.path[1:]) or None


def assert_allowed_url(url: str) -> str:
    """
    Validate that a URL is safe to fetch (SSRF protection).
    Raises ValueError if the URL is not allowed.
    - Only HTTPS
    - Hostname must be in the trusted set (configured S3 bucket + CloudFront domain)
    - Resolved IP must not be private/loopback
    """
    parsed = urlparse(url)

    if parsed.scheme != "https":
        raise ValueError(f"Disallowed URL scheme: {parsed.scheme!r}")

    if parsed.username or parsed.password:
        raise ValueError("Disallowed URL credentials")

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("Missing hostname in URL")

    trusted_hostnames = _get_trusted_hostnames()
    if hostname not in trusted_hostnames:
        raise ValueError(f"Disallowed hostname: {hostname!r}")

    try:
        resolved_ips = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Unable to resolve hostname: {hostname!r}") from exc

    addresses = [ipaddress.ip_address(sockaddr[0]) for _, _, _, _, sockaddr in resolved_ips]

    def internal(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved

    if get_settings().rc3_durable_runtime_enabled:
        # Audit P0.2 (PERF-11): the sandbox's resolver answers our own CloudFront host with a
        # public address and an IPv6 ULA (fd00::), and every first-party sheet was refused. The
        # hostname is already one of ours; refuse only when none of its addresses is public.
        if addresses and all(internal(ip) for ip in addresses):
            raise ValueError(f"Disallowed resolved IP for {hostname!r}: {addresses[0]}")
        return url

    for ip in addresses:
        if internal(ip):
            raise ValueError(f"Disallowed resolved IP for {hostname!r}: {ip}")

    return url

logger = logging.getLogger(__name__)
settings = get_settings()

# Lazy-initialized S3 client
_s3_client = None


def get_s3_client():
    """Get or create S3 client."""
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            region_name=settings.aws_region,
        )
    return _s3_client


def get_video_url(file_name: str) -> str:
    """
    Get the CloudFront URL for a video file.

    Args:
        file_name: S3 object key (e.g., 'sora_1234567890_jobid.mp4')

    Returns:
        Full CloudFront URL
    """
    return f"https://{settings.cloudfront_domain}/{file_name}"


async def upload_video(
    video_bytes: bytes,
    file_name: str,
    content_type: str = "video/mp4",
) -> str:
    """
    Upload video to S3.

    Args:
        video_bytes: Video file content
        file_name: S3 object key
        content_type: MIME type

    Returns:
        CloudFront URL of the uploaded video
    """
    client = get_s3_client()

    try:
        client.put_object(
            Bucket=settings.videos_bucket,
            Key=file_name,
            Body=video_bytes,
            ContentType=content_type,
        )
        logger.info(f"Uploaded video to S3: {file_name}")
        return get_video_url(file_name)
    except ClientError as e:
        logger.error(f"Failed to upload video to S3: {e}")
        raise


async def delete_video(file_name: str) -> bool:
    """
    Delete video from S3.

    Args:
        file_name: S3 object key

    Returns:
        True if deleted successfully
    """
    client = get_s3_client()

    try:
        client.delete_object(
            Bucket=settings.videos_bucket,
            Key=file_name,
        )
        logger.info(f"Deleted video from S3: {file_name}")
        return True
    except ClientError as e:
        logger.error(f"Failed to delete video from S3: {e}")
        return False


async def delete_videos(file_names: list[str]) -> int:
    """
    Delete multiple videos from S3.

    Args:
        file_names: List of S3 object keys

    Returns:
        Number of successfully deleted files
    """
    if not file_names:
        return 0

    client = get_s3_client()

    try:
        response = client.delete_objects(
            Bucket=settings.videos_bucket,
            Delete={
                "Objects": [{"Key": name} for name in file_names],
                "Quiet": True,
            },
        )
        deleted_count = len(file_names) - len(response.get("Errors", []))
        logger.info(f"Deleted {deleted_count} videos from S3")
        return deleted_count
    except ClientError as e:
        logger.error(f"Failed to delete videos from S3: {e}")
        return 0


def generate_video_filename(
    provider_id: Literal["sora", "veo3"],
    job_id: str,
) -> str:
    """
    Generate a unique filename for a video.

    Args:
        provider_id: Provider ID
        job_id: Provider's job ID

    Returns:
        Filename like 'sora_1234567890_jobid.mp4'
    """
    import time

    # Sanitize job_id (replace / with _)
    safe_job_id = job_id.replace("/", "_")
    timestamp = int(time.time() * 1000)
    return f"{provider_id}_{timestamp}_{safe_job_id}.mp4"


# ============================================================================
# Image-specific S3 operations
# ============================================================================


def get_image_url(file_name: str) -> str:
    """
    Get the CloudFront URL for an image file.

    Args:
        file_name: S3 object key

    Returns:
        Full CloudFront URL
    """
    return f"https://{settings.cloudfront_domain}/{file_name}"


async def upload_image(
    image_bytes: bytes,
    file_name: str,
    content_type: str = "image/png",
) -> str:
    """
    Upload image to S3.

    Args:
        image_bytes: Image file content
        file_name: S3 object key
        content_type: MIME type

    Returns:
        CloudFront URL of the uploaded image
    """
    client = get_s3_client()

    try:
        client.put_object(
            Bucket=settings.videos_bucket,  # Using same bucket for images
            Key=file_name,
            Body=image_bytes,
            ContentType=content_type,
        )
        logger.info(f"Uploaded image to S3: {file_name}")
        return get_image_url(file_name)
    except ClientError as e:
        logger.error(f"Failed to upload image to S3: {e}")
        raise


def _normalize_key_segment(value: str) -> str:
    """Sanitize segments that become part of S3 keys."""
    return value.replace("/", "_")


def get_eval_frame_key(project_id: str, job_id: str, index: int) -> str:
    """S3 key for one sampled evaluation frame of a rendered clip (#869 WP6).

    Deterministic in (project, job, index) so a rerun overwrites its own frames instead of
    accumulating a second copy — frames are extracted once on the CPU worker and reused by
    every later evaluation pass rather than re-decoded per pass.
    """
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(job_id)
    return f"mithril/eval/frames/{safe_project}/{safe_job}/frame_{index:02d}.jpg"


async def upload_binary_object(
    key: str,
    data: bytes,
    *,
    content_type: str = "application/octet-stream",
    bucket: str | None = None,
) -> str:
    """
    Upload a binary blob to S3.

    Returns the CloudFront URL when the object landed in the default (CDN-fronted) videos
    bucket, and an `s3://bucket/key` URI otherwise — the CloudFront domain only fronts the
    videos bucket, so handing back a CDN URL for an override bucket would be a 404 dressed
    as a link.

    Args:
        key: Object key within the bucket.
        data: Raw bytes.
        content_type: MIME type for the object.
        bucket: Optional bucket override (defaults to the videos bucket).
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    try:
        client.put_object(
            Bucket=target_bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        logger.info(f"Uploaded binary object to S3: {key}")
        if target_bucket == settings.videos_bucket and settings.cloudfront_domain:
            return get_image_url(key)
        return f"s3://{target_bucket}/{key}"
    except ClientError as exc:
        logger.error(f"Failed to upload binary object {key} to S3: {exc}")
        raise


def get_story_splitter_input_key(project_id: str, job_id: str) -> str:
    """Generate S3 key for storing raw story splitter input text."""
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(job_id)
    return f"mithril/story-splitter/inputs/{safe_project}/{safe_job}.txt"


def get_story_splitter_result_key(project_id: str, job_id: str) -> str:
    """Generate S3 key for storing story splitter output JSON."""
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(job_id)
    return f"mithril/story-splitter/results/{safe_project}/{safe_job}.json"


def get_id_converter_chunk_key(project_id: str, batch_job_id: str, index: int) -> str:
    """S3 key for one tagged IdConverter chunk. Mirrors the frontend `id-converter/` prefix."""
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(batch_job_id)
    return f"mithril/{safe_project}/id-converter/{safe_job}/chunk-{index:04d}.txt"


def get_id_converter_chapter_converted_key(project_id: str, batch_job_id: str, chapter_id: str) -> str:
    """S3 key for one chapter's joined tagged output of a Single Chapter batch job (#1035)."""
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(batch_job_id)
    safe_chapter = _normalize_key_segment(chapter_id)
    return f"mithril/{safe_project}/id-converter/{safe_job}/chapter-{safe_chapter}.txt"


def get_id_converter_converted_key(project_id: str, batch_job_id: str) -> str:
    """S3 key for the joined IdConverter output of a finished batch job."""
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(batch_job_id)
    return f"mithril/{safe_project}/id-converter/{safe_job}/converted.txt"


async def upload_text_object(
    key: str,
    text: str,
    *,
    content_type: str = "text/plain",
    bucket: str | None = None,
) -> None:
    """
    Upload a UTF-8 text blob to S3.

    Args:
        key: Object key within the bucket.
        text: UTF-8 string payload.
        content_type: MIME type for the object.
        bucket: Optional bucket override.
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    try:
        client.put_object(
            Bucket=target_bucket,
            Key=key,
            Body=text.encode("utf-8"),
            ContentType=content_type,
        )
        logger.info(f"Uploaded text object to S3: {key}")
    except ClientError as exc:
        logger.error(f"Failed to upload text object {key} to S3: {exc}")
        raise


async def upload_json_object(
    key: str,
    payload: Any,
    *,
    bucket: str | None = None,
) -> None:
    """
    Upload arbitrary JSON-serializable data to S3.
    """
    text = json.dumps(payload, ensure_ascii=False)
    await upload_text_object(key, text, content_type="application/json", bucket=bucket)


# Network-level failures that are worth retrying; ClientError (NoSuchKey, AccessDenied, ...) is not.
_TRANSIENT_S3_ERRORS = (
    EndpointConnectionError,
    ConnectTimeoutError,
    ReadTimeoutError,
    ConnectionClosedError,
)
_DOWNLOAD_MAX_ATTEMPTS = 4
_DOWNLOAD_BACKOFF_BASE_SECONDS = 1.0


def _read_object_bytes(client, bucket: str, key: str) -> bytes:
    response = client.get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


async def download_binary_object(
    key: str,
    *,
    bucket: str | None = None,
) -> bytes:
    """Download an object's bytes from S3 (the videos bucket by default).

    Transient network errors are retried with exponential backoff, like
    ``download_text_object``; a ``ClientError`` (missing key, access) is re-raised at once.
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    for attempt in range(1, _DOWNLOAD_MAX_ATTEMPTS + 1):
        try:
            return await asyncio.to_thread(_read_object_bytes, client, target_bucket, key)
        except _TRANSIENT_S3_ERRORS as exc:
            if attempt == _DOWNLOAD_MAX_ATTEMPTS:
                logger.error(
                    f"Failed to download {key} from S3 after {attempt} attempts: "
                    f"{type(exc).__name__}: {exc}"
                )
                raise
            await asyncio.sleep(_DOWNLOAD_BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
        except ClientError as exc:
            logger.error(f"Failed to download {key} from S3: {exc}")
            raise


async def download_text_object(
    key: str,
    *,
    bucket: str | None = None,
) -> str:
    """
    Download a UTF-8 text object from S3.

    Transient network errors (e.g. WSL has no outbound route yet) are retried with
    exponential backoff; the last one is re-raised so callers can tell a connectivity
    failure from a missing object.
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    for attempt in range(1, _DOWNLOAD_MAX_ATTEMPTS + 1):
        try:
            body = await asyncio.to_thread(_read_object_bytes, client, target_bucket, key)
            if isinstance(body, bytes):
                return body.decode("utf-8")
            return str(body)
        except _TRANSIENT_S3_ERRORS as exc:
            if attempt == _DOWNLOAD_MAX_ATTEMPTS:
                logger.error(
                    f"Failed to download text object {key} from S3 after {attempt} attempts: "
                    f"{type(exc).__name__}: {exc}"
                )
                raise
            delay = _DOWNLOAD_BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
            logger.warning(
                f"Transient S3 error downloading {key} (attempt {attempt}/{_DOWNLOAD_MAX_ATTEMPTS}), "
                f"retrying in {delay:.0f}s: {type(exc).__name__}: {exc}"
            )
            await asyncio.sleep(delay)
        except ClientError as exc:
            logger.error(f"Failed to download text object {key} from S3: {exc}")
            raise


async def download_json_object(
    key: str,
    *,
    bucket: str | None = None,
) -> Any:
    """
    Download JSON data stored in S3 and parse it.
    """
    text = await download_text_object(key, bucket=bucket)
    return json.loads(text)


def _list_pages(client, bucket: str, prefix: str, delimiter: str) -> tuple[list[str], list[tuple[str, int]]]:
    prefixes: list[str] = []
    objects: list[tuple[str, int]] = []
    kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix}
    if delimiter:
        kwargs["Delimiter"] = delimiter
    for page in client.get_paginator("list_objects_v2").paginate(**kwargs):
        prefixes.extend(p["Prefix"] for p in page.get("CommonPrefixes") or [])
        objects.extend((o["Key"], int(o.get("Size") or 0)) for o in page.get("Contents") or [])
    return prefixes, objects


async def list_prefixes(
    prefix: str,
    *,
    bucket: str | None = None,
    delimiter: str = "/",
) -> tuple[list[str], list[tuple[str, int]]]:
    """List what lies under ``prefix`` (the videos bucket by default), across every page (#1086 T1).

    Returns ``(prefixes, objects)``. With the default ``delimiter="/"``, ``prefixes`` holds the folders one level
    down (``prefix + "<name>/"``) and ``objects`` holds only the keys directly under ``prefix``, as ``(key, size)``.
    With ``delimiter=""`` every key under ``prefix`` is listed and ``prefixes`` is empty.
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    try:
        return await asyncio.to_thread(_list_pages, client, target_bucket, prefix, delimiter)
    except ClientError as exc:
        logger.error(f"Failed to list {prefix} in S3: {exc}")
        raise


async def delete_object(
    key: str,
    *,
    bucket: str | None = None,
) -> None:
    """
    Delete an S3 object; ignores missing objects.
    """
    client = get_s3_client()
    target_bucket = bucket or settings.videos_bucket
    try:
        client.delete_object(Bucket=target_bucket, Key=key)
        logger.info(f"Deleted object from S3: {key}")
    except ClientError as exc:
        logger.warning(f"Failed to delete object {key} from S3: {exc}")


async def download_image(url: str) -> bytes:
    """
    Download image from URL (supports S3/CloudFront URLs).
    Validates the URL against an allowlist before fetching (SSRF protection).

    Args:
        url: Image URL (must be HTTPS and hosted on a trusted S3/CDN domain)

    Returns:
        Image bytes
    """
    import httpx

    assert_allowed_url(url)  # raises ValueError if not allowed

    # Reconstruct URL from parsed components so CodeQL can trace the sanitized value.
    _parsed = urlparse(url)
    _safe_url = f"https://{_parsed.hostname}{_parsed.path}"
    if _parsed.query:
        _safe_url += f"?{_parsed.query}"

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
        response = await client.get(_safe_url)  # codeql[py/full-ssrf]
        if not response.is_success:
            raise Exception(f"Failed to download image: {response.status_code}")
        return response.content


def generate_image_filename(
    project_id: str,
    frame_id: str,
    job_id: str,
) -> str:
    """
    Generate a unique filename for a generated image.

    Args:
        project_id: Project ID
        frame_id: Frame ID
        job_id: Job ID

    Returns:
        Filename like 'images/project123/frame456_1234567890.png'
    """
    import time

    timestamp = int(time.time() * 1000)
    # Sanitize IDs (replace / with _)
    safe_project_id = project_id.replace("/", "_")
    safe_frame_id = frame_id.replace("/", "_")
    return f"images/{safe_project_id}/{safe_frame_id}_{timestamp}.png"


def generate_bg_filename(
    project_id: str,
    bg_id: str,
    angle: str,
) -> str:
    """
    Generate a unique filename for a generated background image.

    Args:
        project_id: Project ID
        bg_id: Background ID
        angle: Angle name (e.g., "Front View", "Worm View")

    Returns:
        Filename like 'backgrounds/project123/bg001/front_view_1234567890.png'
    """
    import time

    timestamp = int(time.time() * 1000)
    # Sanitize IDs (replace / with _, spaces with _)
    safe_project_id = project_id.replace("/", "_")
    safe_bg_id = bg_id.replace("/", "_")
    safe_angle = angle.replace(" ", "_").replace("/", "_").lower()
    return f"backgrounds/{safe_project_id}/{safe_bg_id}/{safe_angle}_{timestamp}.png"


def generate_prop_design_sheet_filename(
    project_id: str,
    prop_id: str,
) -> str:
    """
    Generate a unique filename for a generated prop design sheet image.

    Args:
        project_id: Project ID
        prop_id: Prop ID

    Returns:
        Filename like 'props/project123/prop001/design_sheet_1234567890.png'
    """
    import time

    timestamp = int(time.time() * 1000)
    # Sanitize IDs (replace / with _, spaces with _)
    safe_project_id = project_id.replace("/", "_")
    safe_prop_id = prop_id.replace("/", "_").replace(" ", "_")
    return f"props/{safe_project_id}/{safe_prop_id}/design_sheet_{timestamp}.png"


def generate_panel_filename(
    project_id: str,
    panel_id: str,
    job_id: str,
) -> str:
    """
    Generate a unique filename for a generated panel image.

    Uses project-based path to match ImageSplitter's pattern:
    - ImageSplitter stores at: mithril/{projectId}/i2v/panels/
    - Panel Editor stores at:  mithril/{projectId}/i2v/edited-panels/

    Args:
        project_id: Project ID
        panel_id: Panel ID
        job_id: Job ID

    Returns:
        Filename like 'mithril/project123/i2v/edited-panels/panel456_1234567890.png'
    """
    import time

    timestamp = int(time.time() * 1000)
    # Sanitize IDs (replace / with _)
    safe_project_id = project_id.replace("/", "_")
    safe_panel_id = panel_id.replace("/", "_")
    return f"mithril/{safe_project_id}/i2v/edited-panels/{safe_panel_id}_{timestamp}.png"


def generate_panel_colorizer_filename(
    project_id: str,
    panel_id: str,
    job_id: str,
) -> str:
    """
    Generate a unique filename for a colorized panel image.

    Args:
        project_id: Project ID
        panel_id: Panel ID
        job_id: Job ID

    Returns:
        Filename like 'mithril/project123/i2v/colorized-panels/panel456_1234567890.png'
    """
    import time

    timestamp = int(time.time() * 1000)
    safe_project_id = project_id.replace("/", "_")
    safe_panel_id = panel_id.replace("/", "_")
    return f"mithril/{safe_project_id}/i2v/colorized-panels/{safe_panel_id}_{timestamp}.png"


def get_webtoon_reframe_key(
    project_id: str, page_index: int, panel_index: int, job_id: str
) -> str:
    """
    Generate an S3 key for a completed webtoon reframe output PNG.

    The ``job_id`` suffix makes the key unique per reframe run. Without it the key
    is deterministic per panel, so re-reframing overwrites the same S3 object and
    CloudFront keeps serving the stale edge-cached copy — the viewer sees the
    previous reframe instead of the new one. (Every other generator appends a
    timestamp/job id for the same reason.)

    Args:
        project_id: Project ID
        page_index: Zero-based page index
        panel_index: Zero-based panel index within the page
        job_id: The reframe job ID, used to make the key unique per run

    Returns:
        S3 key like ``projects/{project_id}/webtoon/reframe/page_{page_index}/panel_{panel_index}_{job_id}.png``
    """
    safe_project = _normalize_key_segment(project_id)
    safe_job = _normalize_key_segment(job_id)
    return (
        f"projects/{safe_project}/webtoon/reframe/"
        f"page_{page_index}/panel_{panel_index}_{safe_job}.png"
    )


def get_bubble_crop_key(project_id: str, page_index: int, bubble_id: str) -> str:
    """
    Generate an S3 key for a single bubble crop PNG.

    Args:
        project_id: Project ID
        page_index: Zero-based page index within the project
        bubble_id: UUID string identifying the bubble

    Returns:
        S3 key like ``projects/{project_id}/webtoon/bubbles/page_{page_index}/{bubble_id}.png``
    """
    safe_project = _normalize_key_segment(project_id)
    safe_bubble = _normalize_key_segment(bubble_id)
    return f"projects/{safe_project}/webtoon/bubbles/page_{page_index}/{safe_bubble}.png"


async def upload_reference_images(
    project_id: str,
    frame_id: str,
    images: list[tuple[bytes, str]],  # List of (image_bytes, category)
) -> list[str]:
    """
    Upload reference images to S3 for job processing.

    Args:
        project_id: Project ID
        frame_id: Frame ID
        images: List of (image_bytes, category) tuples

    Returns:
        List of S3 URLs
    """
    import time

    urls = []
    timestamp = int(time.time() * 1000)
    safe_project_id = project_id.replace("/", "_")
    safe_frame_id = frame_id.replace("/", "_")

    for i, (img_bytes, category) in enumerate(images):
        file_name = f"refs/{safe_project_id}/{safe_frame_id}_{timestamp}_{category}_{i}.webp"
        url = await upload_image(img_bytes, file_name, "image/webp")
        urls.append(url)

    return urls

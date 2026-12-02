"""SR-13, SR-14, SR-15 (Phase 0, P0-4d): what the video assemble, splitter and inpaint jobs may read for their user.

The three jobs read sources their request names and write their results under the request's project. Each submit
route, and each worker again before its first read, checks:

- the project: ``require_project_access`` (the project exists and the user owns it or is an admin by
  ``mithrilUsers``), through ``has_project_access`` of the shared video key rule (P0-4c);
- a source URL (the splitter's and the inpaint's ``s3_video_url``, the assemble's ``audio_url``): an ``https`` address
  on the videos CDN (``CLOUDFRONT_DOMAIN``) with no user, port, query or fragment, whose key (the path decoded once,
  as S3 reads it behind the CDN, and as ``locate`` in ``src/lib/proxyReadAccess.ts`` places it) is either under the
  job's own project or a root-level generated video file the user may read (``may_read_video``: every job that made
  it is on a project the user may use). Any other address, host or key is refused. The worker never fetches the
  request's string: it fetches the address the server builds from the checked key (``source_url``);
- another job named by ID (the assemble's ``restyle_job_ids``): a well-formed ID of a ``video_restyle`` job on the same
  project; its video is read from the address the server builds from that job's own ``s3_file_name``;
- a ``gs://`` URI (the inpaint's ``video_gcs_uri`` and ``mask_gcs_uri``): only the form the signed-upload route
  derives for that project, ``gs://{GCS_INPUT_BUCKET}/video-inpaint/{project}/{video|mask}/{uuid4}_{name}``.

Every read is server-side. The refusal text is fixed; logs carry the user ID, never a key, URL or URI.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import quote, unquote, urlsplit

from app.api.deps import CurrentUser
from app.api.video_key_access import has_project_access, key_access, may_read_video
from app.config import get_settings

REFUSED = "This job names a project, job or file its user may not use"
# The most restyle segments one assemble job may name, refused before any lookup (as the export's clips).
MAX_RESTYLE_JOBS = 200
# A job document ID as the queue makes them (uuid4); never a path.
_JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# A `%` must start a two-digit escape (`decodeURIComponent` refuses anything else).
_BAD_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_ENCODED_SEPARATOR = re.compile(r"%2f|%5c", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# The upload name the signed-upload route derives: `{uuid4}_{file name}`.
_UPLOAD_NAME = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_.+")


class VideoJobRefused(Exception):
    """A video job names a project, job, file or URI its user may not use. Fixed text only."""

    def __init__(self) -> None:
        super().__init__(REFUSED)


def _cdn_host() -> str:
    """The videos CDN host in lower case, or ``""`` when none is configured (then every source is refused)."""
    value = get_settings().cloudfront_domain.strip()
    return (urlsplit(value if "://" in value else f"https://{value}").hostname or "").lower()


def source_key(url: object) -> str | None:
    """The key of the videos bucket an address on the videos CDN reads, or ``None`` for anything else."""
    host = _cdn_host()
    if not host or not isinstance(url, str) or _CONTROL.search(url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or (parts.hostname or "").lower() != host:
        return None
    if parts.username is not None or parts.password is not None or port is not None or parts.query or parts.fragment:
        return None
    if "?" in url or "#" in url or not parts.path.startswith("/"):
        return None
    raw = parts.path[1:]
    if not raw or _ENCODED_SEPARATOR.search(raw) or _BAD_ESCAPE.search(raw):
        return None
    try:
        return unquote(raw, errors="strict")
    except UnicodeDecodeError:
        return None


def source_url(key: str) -> str:
    """The address the server fetches for a checked key: the videos CDN, the key escaped once (S3 decodes it once).
    With no CDN host configured, nothing is built: refused (P4d-R1-L1), never a placeholder host."""
    host = _cdn_host()
    if not host:
        raise VideoJobRefused()
    return f"https://{host}/{quote(key, safe='/')}"


async def may_use_key(user: CurrentUser, project_id: str, key: object) -> bool:
    """A key under the job's own project, or a root-level generated video file the user may read."""
    if not isinstance(key, str):
        return False
    kind, value = key_access(key)
    if kind == "project":
        return value == project_id
    if kind == "video-file":
        return await may_read_video(user, key)
    return False


def gcs_upload_ok(uri: object, project_id: str, folder: str) -> bool:
    """Whether ``uri`` is one the signed-upload route derived for ``project_id`` in ``folder`` (``video`` or ``mask``)."""
    bucket = get_settings().gcs_input_bucket
    prefix = f"gs://{bucket}/"
    if not bucket or not isinstance(uri, str) or not uri.startswith(prefix) or _CONTROL.search(uri) or "\\" in uri:
        return False
    segments = uri[len(prefix):].split("/")
    return (
        len(segments) == 4
        and segments[0] == "video-inpaint"
        and segments[1] == project_id
        and segments[2] == folder
        and _UPLOAD_NAME.fullmatch(segments[3]) is not None
    )


def upload_name_ok(name: object) -> bool:
    """A file name the signed-upload route may put in a blob name: one segment, no separator or control character."""
    return (
        isinstance(name, str)
        and 0 < len(name) <= 255
        and name not in (".", "..")
        and "/" not in name
        and "\\" not in name
        and not _CONTROL.search(name)
    )


async def check_project(user: CurrentUser, project_id: str) -> None:
    if not await has_project_access(project_id, user):
        raise VideoJobRefused()


async def check_source(user: CurrentUser, project_id: str, url: object) -> str:
    """Raise unless the user may use the project and ``url`` is an allowed source; return the address to fetch."""
    await check_project(user, project_id)
    key = source_key(url)
    if key is None or not await may_use_key(user, project_id, key):
        raise VideoJobRefused()
    return source_url(key)


def restyle_ids_ok(job_ids: Iterable[object]) -> bool:
    return all(isinstance(j, str) and _JOB_ID.fullmatch(j) for j in job_ids)


def check_restyle_job(job: object, project_id: str) -> None:
    """Raise unless ``job`` is a ``video_restyle`` job on ``project_id`` (its document, read server-side)."""
    from app.models.job import JobType

    if job is None or getattr(job, "type", None) != JobType.VIDEO_RESTYLE or getattr(job, "project_id", None) != project_id:
        raise VideoJobRefused()


def restyle_source(job: object, project_id: str) -> str:
    """The address of a checked restyle job's video, built from its own ``s3_file_name``."""
    check_restyle_job(job, project_id)
    key = getattr(job, "s3_file_name", None)
    if not isinstance(key, str):
        raise VideoJobRefused()
    kind, value = key_access(key)
    if kind == "video-file" or (kind == "project" and value == project_id):
        return source_url(key)
    raise VideoJobRefused()

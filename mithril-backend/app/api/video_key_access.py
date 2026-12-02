"""SR-12 (Phase 0, P0-4c): which keys of the videos bucket an audio job may read for its user.

The audio export and embed jobs read the keys their request names and write their results under the request's
project. Both submit routes, and both workers before their first read, check:

- the project: ``require_project_access`` (the project exists and the user owns it or is an admin by
  ``mithrilUsers``), which covers every key derived from it (the ZIP, the embed results, the speech cache);
- every key the request names: the Next.js video routes' rule (``mayReadVideo`` in ``src/lib/proxyReadAccess.ts``),
  ported here. A key is placed by its prefix: a project's key is its owner's or an admin's; a root-level video file is
  readable when every job that names it (``job_queue.s3_file_name``) is on a project the user may use; anything else,
  the anime-background tool's files included, is for admins only. A key with an empty, ``.`` or ``..`` segment, a
  backslash or a control character is nobody's;
- the embed's ``dialogue_hash``: 64 lower-case hex characters (``sha256Hex`` on the page), so the derived cache key
  holds no other path.

Every read is server-side (Firestore through the backend's own credentials). The refusal text is fixed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from fastapi import HTTPException

from app.api.deps import CurrentUser
from app.api.rc3_access import require_project_access

_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# Prefixes whose second segment is the project (as `PROJECT_AT_2` in proxyReadAccess.ts).
_PROJECT_AT_2 = frozenset({"projects", "images", "backgrounds", "props", "refs", "rc3", "story-adaptation", "video-splitter"})
# `mithril/{segment}` names that are the app's own folders, never projects (`MITHRIL_RESERVED`).
_MITHRIL_RESERVED = frozenset({"temp", "3d-screenshots", "rc3", "story-splitter", "eval"})
# A root-level video file as the video workers name them (`ROOT_VIDEO_FILE`).
_ROOT_VIDEO_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,250}\.mp4")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DIALOGUE_HASH = re.compile(r"[0-9a-f]{64}")


class AudioJobRefused(Exception):
    """An audio job names a project or a file its user may not use, or a malformed dialogue hash. Fixed text only."""

    def __init__(self, invalid: bool = False) -> None:
        self.invalid = invalid
        super().__init__("The dialogue hash is malformed" if invalid else "This job names a project or file its user may not use")


def key_access(key: str) -> tuple[str, str | None]:
    """Who may read ``key``: ``("project", id)``, ``("video-file", name)``, ``("signed-in", None)``,
    ``("admin", None)`` or ``("invalid", None)`` (``keyAccess`` in proxyReadAccess.ts)."""
    segments = key.split("/")
    if any(s in ("", ".", "..") or "\\" in s or _CONTROL.search(s) for s in segments):
        return ("invalid", None)

    def project_at(index: int) -> tuple[str, str | None]:
        if len(segments) <= index + 1 or not _PROJECT_ID.fullmatch(segments[index]):
            return ("invalid", None)
        return ("project", segments[index])

    first = segments[0]
    second = segments[1] if len(segments) > 1 else None
    third = segments[2] if len(segments) > 2 else None
    if len(segments) == 1:
        return ("video-file", first) if _ROOT_VIDEO_FILE.fullmatch(first) else ("admin", None)
    if first == "mithril":
        if second not in _MITHRIL_RESERVED:
            return project_at(1)
        if second == "rc3":
            return project_at(2)
        if second == "story-splitter" and third in ("inputs", "results"):
            return project_at(3)
        if second == "eval" and third == "frames":
            return project_at(3)
        if second == "temp" and third == "video-frames":
            return project_at(3)
        return ("admin", None)
    if first in _PROJECT_AT_2:
        return project_at(1)
    if first in ("rc3-bible", "voice-bible") and second == "projects":
        return project_at(2)
    if first == "tools" and second == "anime-bg" and len(segments) >= 4:
        return ("signed-in", None)
    return ("admin", None)


async def is_admin(user: CurrentUser) -> bool:
    """An admin by ``mithrilUsers/{uid}`` (as ``require_project_access``), never by the role the proxy forwards."""
    from app.services.credits import get_credits_service

    return bool(user.uid) and await get_credits_service().is_admin(user.uid)


async def has_project_access(project_id: str, user: CurrentUser) -> bool:
    """``require_project_access`` as a yes or no (the same rule, the same reads)."""
    try:
        await require_project_access(project_id, user)
    except HTTPException:
        return False
    return True


async def projects_of_video_file(name: str) -> list[str]:
    """The projects of the jobs that made a root-level video file (``job_queue.s3_file_name``), exact match only."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    from app.services.firestore import get_db

    snapshot = await get_db().collection("job_queue").where(filter=FieldFilter("s3_file_name", "==", name)).get()
    jobs = [doc.to_dict() or {} for doc in snapshot]
    return [job.get("project_id") for job in jobs if job.get("s3_file_name") == name]


async def may_read_video(user: CurrentUser, key: str) -> bool:
    """Whether ``user`` may read ``key`` of the videos bucket (``mayReadVideo`` in proxyReadAccess.ts)."""
    if not isinstance(key, str):
        return False
    kind, value = key_access(key)
    if kind == "project":
        return await has_project_access(value, user)
    if kind == "video-file":
        if await is_admin(user):
            return True
        projects = await projects_of_video_file(value)
        # A file with no job cannot be shown to be anyone's: admins only.
        if not projects:
            return False
        for project_id in dict.fromkeys(projects):
            if not isinstance(project_id, str) or not await has_project_access(project_id, user):
                return False
        return True
    if kind in ("signed-in", "admin"):
        return await is_admin(user)
    return False


async def check_audio_job(
    user: CurrentUser, project_id: str, keys: Iterable[str | None], dialogue_hash: str | None = None
) -> None:
    """Raise ``AudioJobRefused`` unless the user may use the project and read every named key (each distinct key once,
    in order), and the dialogue hash, when given, is well formed. Nothing is read from S3 here."""
    if dialogue_hash is not None and not (isinstance(dialogue_hash, str) and _DIALOGUE_HASH.fullmatch(dialogue_hash)):
        raise AudioJobRefused(invalid=True)
    if not await has_project_access(project_id, user):
        raise AudioJobRefused()
    for key in dict.fromkeys(k for k in keys if k):
        if not await may_read_video(user, key):
            raise AudioJobRefused()

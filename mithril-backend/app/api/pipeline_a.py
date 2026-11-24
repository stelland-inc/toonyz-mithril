"""Audit P3.3 (VIS-23, VOX-14, DUR-13): Pipeline A frozen, behind ``PIPELINE_A_FROZEN`` (default off).

The decision (2026-11-15): Pipeline A, the older text-to-video and webnovel-trailer path, is frozen.
Its projects stay readable and exportable, but nothing new is generated in them. The guard sits on
the generation routers and refuses a write (POST, PUT, PATCH) whose project is a Pipeline A type.
RC3 projects (``*-rc3``) and every other product line pass, so routers shared with them stay
usable. Reads, cancels and exports are never refused.

Turn it on only where RC3 serves text-to-video: with it on and RC3 off, no text-to-video path
remains.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status

from app.config import get_settings

PIPELINE_A_TYPES = frozenset({
    "text-to-video", "text-to-video-nsfw", "text-to-video-anime-bg", "text-to-video-nsfw-anime-bg",
    "webnovel-trailer", "webnovel-trailer-nsfw",
})
WRITES = frozenset({"POST", "PUT", "PATCH"})
FROZEN_MESSAGE = (
    "Pipeline A is frozen: this project stays readable and exportable, but nothing new is generated in it. "
    "Use an RC3 project."
)


def project_ids(body: Any) -> list[str]:
    """The project IDs a request names: top level, or in a list of jobs (a batch)."""
    if not isinstance(body, dict):
        return []
    found = [body.get("project_id"), body.get("projectId")]
    for key in ("jobs", "requests", "items"):
        for item in body.get(key) or []:
            if isinstance(item, dict):
                found += [item.get("project_id"), item.get("projectId")]
    return list(dict.fromkeys(str(p) for p in found if p))


def refuses(method: str, path: str, project_types: list[str | None]) -> bool:
    """Whether the frozen pipeline refuses this request. Pure."""
    if method not in WRITES or "/cancel" in path:
        return False
    return any(t in PIPELINE_A_TYPES for t in project_types)


async def pipeline_a_guard(request: Request) -> None:
    """The router dependency: 423 for a generation in a Pipeline A project while it is frozen."""
    if not get_settings().pipeline_a_frozen or request.method not in WRITES:
        return
    try:
        body = await request.json()
    except Exception:
        return
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    types = [((await runs.get_project(pid)) or {}).get("projectType") for pid in project_ids(body)[:5]]
    if refuses(request.method, request.url.path, types):
        raise HTTPException(status_code=status.HTTP_423_LOCKED,
                            detail={"code": "pipeline_a_frozen", "message": FROZEN_MESSAGE})

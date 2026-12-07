"""Who may decide on an RC3 project (audit P0.3, UX-07).

The review override, approvals and accepting a blocked cut record a person's decision, but any
signed-in user could make them for any project: the proxy lets every role through and no RC3 route
checked the project. The rule here is the page's own (`hasProjectAccess` in
`src/components/Mithril/services/firestore/projects.ts`): an admin, or the project's owner.
Always applied (the workflow contract, always on since intent/1080-rc3-switches-are-too-many-to-set).
"""

import logging
import re
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import HTTPException, Request, Response, status
from fastapi.routing import APIRoute

from app.api.deps import CurrentUser
from app.core.series_link import SeriesLinkChanged, bind_checked_series
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)


async def require_project_decider(project_id: str, user: CurrentUser) -> None:
    """403 unless ``user`` is an admin or owns ``project_id``."""
    if (getattr(user, "role", None) or "") == "admin":
        return
    project = await get_rc3_run_service().get_project(project_id) or {}
    if project.get("ownerId") and project.get("ownerId") == user.uid:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can make this decision"},
    )


# A project ID as Firestore makes them: no slash, no dot (it is also a segment of the project's S3 keys).
_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


async def require_project_access(project_id: str, user: CurrentUser) -> None:
    """403 unless the project exists and ``user`` owns it or is an admin, always (M1 U3 security: the page's own rule,
    ``hasProjectAccess``). For work started on a project that writes into it: a conversion job becomes the project's
    ``idConverter`` conversion and its S3 files, so no one else may start one. An admin is one by ``mithrilUsers/{uid}``
    (as ``require_admin``), not by the role the proxy forwards."""
    await _accessible_project(project_id, user)


async def accessible_project(project_id: str, user: CurrentUser) -> dict:
    """Phase 0 P0-4h (SR-27): ``require_project_access``, returning the project as its one read stored it, for a route
    that also needs a field of the checked project (its type, for the Pipeline A freeze)."""
    return await _accessible_project(project_id, user)


async def _accessible_project(project_id: str, user: CurrentUser) -> dict:
    """The project as stored, once ``require_project_access``'s rule passes (read once); else its 403."""
    if isinstance(project_id, str) and _PROJECT_ID.fullmatch(project_id):
        project = await get_rc3_run_service().get_project(project_id)
        if project is not None:
            owner = project.get("ownerId")
            if isinstance(owner, str) and owner and owner == user.uid:
                return project
            from app.services.credits import get_credits_service

            if user.uid and await get_credits_service().is_admin(user.uid):
                return project
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can do this"},
    )


async def require_project_and_series_access(project_id: str, user: CurrentUser) -> None:
    """Phase 0 P0-4g (SR-26): ``require_project_access``, and then, when the stored project is in a series,
    ``require_series_access`` on that stored series. For routes that reach records kept at the series level (its
    identity registry, episode list, profiles, masters, Voice Bible, lexicon, ledger guard, other episodes' sheets)
    through the project's ``seriesId``, which the project's owner can change in the browser: owning the project is not
    owning the series it points at. One project read; the series is the one that read returned, never a requested
    one."""
    project = await _accessible_project(project_id, user)
    await _require_stored_series_access(project_id, project, user)


async def require_series_of_project_access(project_id: str, user: CurrentUser) -> None:
    """Phase 0 P0-4g (SR-26): for a route that keeps its own project rule (``require_project_decider``) and still
    reaches series-level records: when the stored project is in a series, ``require_series_access`` on it. Call it
    after the route's own project check."""
    project = await get_rc3_run_service().get_project(project_id)
    await _require_stored_series_access(project_id, project or {}, user)


async def _require_stored_series_access(project_id: str, project: dict, user: CurrentUser) -> None:
    series_id = project.get("seriesId")
    if series_id:
        await require_series_access(series_id, user)
    # Phase 0 P0-4i (SR-30): the series just checked (None: no series) is the only one this request may reach through
    # the project; the store compares every later read of its link with it (``app.core.series_link``).
    bind_checked_series(project_id, series_id)


async def require_project_owner(project_id: str, user: CurrentUser) -> None:
    """403 unless ``user`` owns ``project_id``, always; an admin is no exception (RC4 SA-P4 P4-D-3, owner decision D-9:
    the owner answers state-review items)."""
    project = await get_rc3_run_service().get_project(project_id) or {}
    if project.get("ownerId") and project.get("ownerId") == user.uid:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner can answer its state-review items"},
    )


async def require_series_access(series_id: str, user: CurrentUser) -> None:
    """403 unless the series has an owner and ``user`` is that owner or an admin (by ``mithrilUsers``), always (Phase 0
    P0-5, SR-3): the page's own rule for putting a project in a series (``projects.ts``: a series of one's own, or an
    admin), on the server. For work that reads a series' records (its master characters) or writes into them (its
    guide, its episode counter). The owner is read on the series itself, never from the project's ``seriesId``, which
    the project's owner can change in the browser. A malformed or missing series, or one with no owner, is nobody's; a
    failed read is an error, never access."""
    owner = await get_rc3_run_service().series_owner(series_id) if isinstance(series_id, str) else None
    if owner is not None:
        if owner == user.uid:
            return
        from app.services.credits import get_credits_service

        if user.uid and await get_credits_service().is_admin(user.uid):
            return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the series' owner or an admin can do this"},
    )


async def may_use_series(series_id: str | None, user_id: str | None) -> bool:
    """Phase 0 P0C-SW-2: ``require_series_access`` as a yes or no, for work that runs for a stored user (a job's
    ``user_id``): the same rule and the same reads (the series' owner, or an admin by ``mithrilUsers``). No user is
    nobody. A failed read is raised, never read as access."""
    if not isinstance(user_id, str) or not user_id:
        return False
    try:
        await require_series_access(series_id, CurrentUser(uid=user_id))
    except HTTPException:
        return False
    return True


# Phase 0 P0-4i (SR-30): the series check's refusal, as ``require_series_access`` gives it.
SERIES_FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}


class SeriesCheckedRoute(APIRoute):
    """Phase 0 P0-4i (SR-30): the route class of the routers whose routes check a project's stored series. A
    ``SeriesLinkChanged`` from the store (the project's series link is no longer the one the route checked) is answered
    as the series check answers: the shared 403, the same body a foreign series gets. Every other outcome is
    untouched."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def series_checked_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except SeriesLinkChanged as changed:
                logger.warning(f"[RC3-ACCESS] {request.method} {request.url.path} refused: the series link of project "
                               f"{changed.project_id} changed after its check")
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=dict(SERIES_FORBIDDEN)) from None

        return series_checked_handler

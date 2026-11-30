"""Who may decide on an RC3 project (audit P0.3, UX-07).

The review override, approvals and accepting a blocked cut record a person's decision, but any
signed-in user could make them for any project: the proxy lets every role through and no RC3 route
checked the project. The rule here is the page's own (`hasProjectAccess` in
`src/components/Mithril/services/firestore/projects.ts`): an admin, or the project's owner.
Applied with the workflow contract (``RC3_WORKFLOW_CONTRACT_ENABLED``).
"""

import re

from fastapi import HTTPException, status

from app.api.deps import CurrentUser
from app.config import get_settings
from app.services.firestore import get_rc3_run_service


async def require_project_decider(project_id: str, user: CurrentUser, *, always: bool = False) -> None:
    """403 unless ``user`` is an admin or owns ``project_id``: with the workflow contract, or ``always`` (RC4 SA-P4
    P4-D-2, owner decision K-7: a v4 direction's approval, whatever the setting is now)."""
    if not (always or get_settings().rc3_workflow_contract_enabled):
        return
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
    if isinstance(project_id, str) and _PROJECT_ID.fullmatch(project_id):
        project = await get_rc3_run_service().get_project(project_id)
        if project is not None:
            owner = project.get("ownerId")
            if isinstance(owner, str) and owner and owner == user.uid:
                return
            from app.services.credits import get_credits_service

            if user.uid and await get_credits_service().is_admin(user.uid):
                return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can do this"},
    )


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

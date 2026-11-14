"""RC3 health (audit P2.2, PERF-20): running jobs with their phase, stuck and retried work, providers.

Read-only. Behind ``rc3_progress_enabled``; any signed-in user of the RC3 lane may read it.
"""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.runtime import health

router = APIRouter(prefix="/rc3-health", tags=["rc3-health"])


@router.get("")
async def get_rc3_health(user: AuthenticatedUser, hours: int = 24) -> dict:
    if not get_settings().rc3_progress_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "progress_disabled", "message": "RC3 progress is off for this deployment"})
    return await health.snapshot(max(1, min(int(hours), 48)))

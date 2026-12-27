"""RC3 test lane router registration behind the `rc3_enabled` kill-switch (#991)."""

from fastapi import Depends, FastAPI

from app.api.deps import require_rc3_enabled
from app.api.routes import (
    rc3_approvals,
    rc3_bible,
    rc3_blocking,
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_direction_jobs,
    rc3_duration_advice,
    rc3_fidelity,
    rc3_finished_video_jobs,
    rc3_frame_jobs,
    rc3_health,
    rc3_identity,
    rc3_music_jobs,
    rc3_places,
    rc3_review,
    rc3_script_jobs,
    rc3_semantic_review_jobs,
    rc3_series_assets,
    rc3_step3_records,
    rc3_storyboard_jobs,
    rc3_video_request_jobs,
    rc3_voice_bible,
    rc3_world,
    rc4_fact_sync,
    rc4_picture_pins,
    rc4_room_records,
    rc4_sheet_looks,
    rc4_step3_impact,
)

RC3_ROUTERS = (
    rc3_script_jobs.router,
    rc3_direction_jobs.router,
    rc3_storyboard_jobs.router,
    rc3_frame_jobs.router,
    rc3_video_request_jobs.router,
    rc3_clip_jobs.router,
    rc3_cut_jobs.router,
    rc3_review.router,
    rc3_voice_bible.router,
    rc3_world.router,
    rc3_approvals.router,
    rc3_health.router,
    rc3_fidelity.router,
    rc3_identity.router,
    rc3_places.router,
    rc3_blocking.router,
    rc3_series_assets.router,
    rc3_bible.router,
    rc3_music_jobs.router,
    rc4_room_records.router,
    rc3_step3_records.router,
    rc3_semantic_review_jobs.router,
    rc4_sheet_looks.router,
    rc4_picture_pins.router,
    rc4_step3_impact.router,
    rc4_fact_sync.router,
    rc3_duration_advice.router,
    rc3_finished_video_jobs.router,
)


def include_rc3_routers(app: FastAPI) -> None:
    """Mount every RC3 router; each request 404s unless `rc3_enabled` is ON."""
    for router in RC3_ROUTERS:
        app.include_router(router, prefix="/api/v1", dependencies=[Depends(require_rc3_enabled)])

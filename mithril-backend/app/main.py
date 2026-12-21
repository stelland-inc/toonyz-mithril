"""FastAPI application entry point."""

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from taskiq import TaskiqState

from app.api.routes import admin, anime_bg, audio_embed_jobs, audio_export_jobs, audio_tts, bg_jobs, character_labeling_jobs, cost_report, credits, direction_analysis_jobs, direction_test, examples, gpu_eval_jobs, health, i2v_storyboard_jobs, id_converter_jobs, image_jobs, jobs, krea_style_converter_jobs, modelslab_style_converter_jobs, monitoring, panel_colorizer_jobs, panel_jobs, panel_splitter_jobs, panorama, prop_design_jobs, qa_review, render_3d, series_video_guide, story_adaptation_jobs, story_splitter_jobs, storyboard_editor_jobs, storyboard_jobs, style_converter_jobs, video_assemble_jobs, video_inpaint_jobs, video_restyle_jobs, video_splitter_jobs, webtoon_bubble_detect_jobs, webtoon_reframe_jobs
from app.api.pipeline_a import pipeline_a_guard
from app.api.rc3_gate import include_rc3_routers
from app.config import get_settings
from app.core.idempotency import IdempotencyMiddleware
from app.observability import (
    CorrelationIdMiddleware,
    init_sentry,
    install_correlation_log_factory,
)
from app.workers.worker_startup import register_state_v2_readers

settings = get_settings()

# Configure logging. `correlation_id` is stamped on every record by the factory
# and defaults to "-" outside a request, so the format string is always safe.
install_correlation_log_factory()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper()),
    format="%(asctime)s - %(name)s - %(levelname)s - [cid=%(correlation_id)s] %(message)s",
)

logger = logging.getLogger(__name__)

# Must run before the app is constructed so startup errors are captured too.
init_sentry("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for startup/shutdown events."""
    # Startup
    logger.info("Starting Mithril Backend...")
    logger.info(f"Debug mode: {settings.debug}")

    # RC4 SA-P4 P4-D-4d (owner decisions AS-16, D1): the API recomputes a v4 direction's derived fields when its owner
    # accepts a staged value, so it registers the v2 readers too, through the worker's own startup hook: the same
    # setting (off: nothing imported or registered), all 17 readers, and the same gap check, before any request. A gap
    # stops the API from starting, as it stops a worker.
    try:
        await register_state_v2_readers(TaskiqState())
    except RuntimeError:
        logger.critical("RC4 v2 reader registry incomplete at API startup; the API will not start")
        raise

    # google-cloud-firestore reads FIRESTORE_EMULATOR_HOST straight from os.environ
    # at client-construction time, not through Settings -- .env alone never reached
    # it. Safe to set this late: get_db() (app/services/firestore.py) constructs the
    # client lazily on first real use, which is always after startup completes.
    if settings.firestore_emulator_host:
        os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host
        logger.info(f"Using Firestore emulator: {settings.firestore_emulator_host}")

    # TODO: Initialize Firebase Admin SDK
    # TODO: Initialize Redis connection pool

    from app.services.scheduler import start_background_tasks, stop_background_tasks

    background_tasks = start_background_tasks()

    yield

    # Shutdown
    logger.info("Shutting down Mithril Backend...")
    await stop_background_tasks(background_tasks)
    # TODO: Close Redis connections


app = FastAPI(
    title="Mithril Backend",
    description="Async job orchestrator for video and image generation pipeline",
    version="0.2.0",
    lifespan=lifespan,
)

# Correlation ID middleware. Added before CORS so it wraps it — every response,
# including CORS preflight failures, carries the ID back.
app.add_middleware(CorrelationIdMiddleware)

# UI/UX handoff P0-2: a paid submit with an Idempotency-Key already seen is refused (409).
app.add_middleware(IdempotencyMiddleware)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://toonyz.com",
        "https://*.toonyz.com",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
# Audit P3.3: generation routers refuse Pipeline A projects while PIPELINE_A_FROZEN is on.
_PIPELINE_A = [Depends(pipeline_a_guard)]
app.include_router(health.router)
app.include_router(jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
# #1165: no pipeline_a_guard; the fixed project id has no project doc.
app.include_router(direction_test.router, prefix="/api/v1")
app.include_router(image_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(bg_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(prop_design_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(panel_jobs.router, prefix="/api/v1")
app.include_router(panel_colorizer_jobs.router, prefix="/api/v1")
app.include_router(id_converter_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(story_splitter_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(character_labeling_jobs.router, prefix="/api/v1")
app.include_router(story_adaptation_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
# RC3 test lane (#979), every route 404s unless RC3_ENABLED (#991).
include_rc3_routers(app)
app.include_router(direction_analysis_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(panel_splitter_jobs.router, prefix="/api/v1")
app.include_router(storyboard_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(i2v_storyboard_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(storyboard_editor_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(style_converter_jobs.router, prefix="/api/v1")
app.include_router(krea_style_converter_jobs.router, prefix="/api/v1")
app.include_router(modelslab_style_converter_jobs.router, prefix="/api/v1")
app.include_router(render_3d.router, prefix="/api/v1")
app.include_router(panorama.router, prefix="/api/v1")
app.include_router(anime_bg.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(credits.router, prefix="/api/v1")
app.include_router(cost_report.router, prefix="/api/v1")  # 12-17: the cost ledger's report
app.include_router(monitoring.router, prefix="/api/v1")
app.include_router(qa_review.router, prefix="/api/v1")
app.include_router(series_video_guide.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(video_inpaint_jobs.router, prefix="/api/v1")
app.include_router(video_restyle_jobs.router, prefix="/api/v1")
app.include_router(audio_export_jobs.router, prefix="/api/v1")
app.include_router(audio_embed_jobs.router, prefix="/api/v1", dependencies=_PIPELINE_A)
app.include_router(audio_tts.router, prefix="/api/v1")
app.include_router(video_assemble_jobs.router, prefix="/api/v1")
app.include_router(video_splitter_jobs.router, prefix="/api/v1")
app.include_router(webtoon_bubble_detect_jobs.router, prefix="/api/v1")
app.include_router(webtoon_reframe_jobs.router, prefix="/api/v1")
app.include_router(gpu_eval_jobs.router, prefix="/api/v1")
app.include_router(examples.router, prefix="/api/v1")

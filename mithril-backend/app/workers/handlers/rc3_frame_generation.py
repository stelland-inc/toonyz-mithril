"""RC3 frame handler (#982): draw one shot's first frame.

Orchestration only; the pure logic is `app/core/rc3_storyboard.py`. One job reads the shot's
05 text from the storyboard doc and the sheet images from the direction's `assetSources`
snapshot, draws one image with A's Gemini image provider, uploads it to
`rc3/{projectId}/{runId}/storyboard/{storyboardId}/frames/{shotId}/{jobId}.png`, and writes
the frame doc `.../storyboards/{storyboardId}/frames/{shotId}`. A redraw pushes the previous
image onto `history` and writes a new `imageKey`; `approval` is never written here.

The Gemini image cost is booked on the credits ledger (#1014) the moment the image call returns,
so a draw that fails later (validation, upload, stale edit) is still counted. It is also recorded
on the frame doc. Booking is fail-open and record-only.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.core import rc3_language, rc3_storyboard
from app.core.image_size_qa import repair_image_to_aspect_ratio
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_image_output
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest
from app.services.firestore import (
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.s3 import download_image, upload_image
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    SHOT_INPUTS_CHANGED_MESSAGE,
    book_rc3_cost,
    image_call,
    direction_changed_since,
    frame_inputs_changed,
    per_shot_storyboard,
    script_changed_since,
    shot_scene_text,
    upload_scene_cards,
)

logger = logging.getLogger(__name__)
settings = get_settings()


async def process_rc3_frame(job_id: str) -> dict:
    """Draw one RC3 shot's first frame and write the frame doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-FRAME] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""
    direction_id = job.rc3_direction_id or ""
    storyboard_id = job.rc3_storyboard_id or ""
    shot_id = job.rc3_shot_id or ""
    ids = (project_id, run_id, direction_id, storyboard_id, shot_id)

    async def write_frame(fields: dict[str, Any]) -> None:
        await runs.upsert_frame(*ids, fields)

    async def fail(code: str, message: str) -> dict:
        await write_frame({"status": "failed", "error": message})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        direction_doc = await runs.get_direction(project_id, run_id, direction_id)
        storyboard_doc = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
        if not direction_doc or not storyboard_doc or not storyboard_doc.get("storyboard"):
            return await fail("invalid_request", "RC3 direction or storyboard document not found")
        frame = next(
            (f for f in storyboard_doc["storyboard"].get("frames") or [] if f.get("shot_id") == shot_id),
            None,
        )
        if frame is None:
            return await fail("invalid_request", f"Shot {shot_id} is not in this storyboard")
        api_key = settings.gemini_api_key or ""
        if not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        image_settings = storyboard_doc.get("imageSettings") or {}
        aspect_ratio = image_settings.get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT
        style_prompt = image_settings.get("stylePrompt") or ""
        # #1027 S9: the sheets as they are now, so a redraw reaches this frame without a new direction.
        sources = await live_asset_sources(runs, project_id, direction_doc)
        # #1037 D7: gated; with the gate off none of this runs and the request is unchanged.
        scene_text: dict[str, str] | None = None
        cards: list[dict[str, Any]] | None = None
        if settings.rc3_scene_text_enabled:
            scene_text = await shot_scene_text(runs, project_id, run_id, direction_doc, shot_id)
            if scene_text:
                cards = await upload_scene_cards(project_id, scene_text)
        request_parts = (
            rc3_storyboard.frame_request(frame, sources, cards)
            if cards
            else rc3_storyboard.frame_request(frame, sources)
        )
        references = request_parts["references"]
        card_refs = request_parts.get("sceneTextRefs") or []
        scene_text_fields = (
            {
                "sceneText": scene_text,
                "sceneTextRefs": card_refs,
                "sceneTextNoRoom": bool(request_parts.get("sceneTextNoRoom")),
            }
            if scene_text is not None
            else {}
        )

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)
        # #1019 S2: `prompt` is about to become the new text, so keep the text of the image
        # in place first. Only written when the frame has none; restore and history read it.
        before = await runs.get_frame(*ids) or {}
        snapshot = (
            {"imagePrompt": rc3_storyboard.image_prompt_snapshot(before)}
            if before.get("imagePrompt") is None
            else {}
        )
        await write_frame(
            {
                **snapshot,
                "status": "drawing",
                "prompt": request_parts["prompt"],
                # Warn-only (#1010 D5): Hangul share of the text sent to the image model.
                "providerTextCheck": rc3_language.provider_text_check(
                    request_parts["prompt"], [r["name"] for r in references]
                ),
                "stylePrompt": style_prompt,
                "aspectRatio": aspect_ratio,
                "references": references,
                **scene_text_fields,
                "jobId": job_id,
                "error": None,
            }
        )

        images: list[bytes] = []
        for reference in references:
            try:
                images.append(await download_image(reference["imageRef"]))
            except Exception as exc:
                logger.warning(f"[RC3-FRAME] {job_id} could not fetch {reference['assetId']}: {exc}")
                return await fail(
                    "provider_error", f"Could not fetch the sheet for {reference['assetId']}: {exc}"
                )

        for card in card_refs:
            try:
                images.append(await download_image(card["imageRef"]))
            except Exception as exc:
                logger.warning(f"[RC3-FRAME] {job_id} could not fetch the text card: {exc}")
                return await fail("provider_error", f"Could not fetch the text card: {exc}")

        image_request = ImageGenerateRequest(
            prompt=request_parts.get("sentPrompt", request_parts["prompt"]),
            style_prompt=style_prompt or None,
            reference_images=images,
            reference_labels=[r["name"] for r in references] + [c["name"] for c in card_refs],
            reference_roles=[r["role"] for r in references] + ["sheet" for _ in card_refs],
            aspect_ratio=aspect_ratio,
            allow_fallback=False,
        )
        validation_error = gemini_image_provider.validate_request(image_request)
        if validation_error:
            return await fail("invalid_request", validation_error)

        started = time.monotonic()
        try:
            image_bytes = await gemini_image_provider.generate_image(image_request, api_key)
            # Audit P2.2 (VIS-24): the model that drew it, at its price.
            call = image_call()
            await book_rc3_cost(job, "gemini", call["costUsd"])
            validate_image_output(image_bytes)
        except Exception as exc:
            logger.exception(f"[RC3-FRAME] {job_id} image call failed")
            return await fail(
                "provider_error",
                f"{type(exc).__name__}: {exc} (prompt length {len(request_parts['prompt'])})",
            )
        latency_ms = int((time.monotonic() - started) * 1000)

        try:
            image_bytes, _ = repair_image_to_aspect_ratio(image_bytes, aspect_ratio)
        except Exception:
            logger.warning(f"[RC3-FRAME] {job_id} aspect-ratio repair failed", exc_info=True)

        image_key = (
            f"rc3/{project_id}/{run_id}/storyboard/{storyboard_id}/frames/{shot_id}/{job_id}.png"
        )
        try:
            image_url = await upload_image(image_bytes, image_key, "image/png")
        except Exception as exc:
            return await fail("internal_error", f"S3 upload failed: {exc}")

        if await script_changed_since(runs, project_id, run_id, direction_doc):
            return await fail("invalid_request", SCRIPT_CHANGED_MESSAGE)
        if per_shot_storyboard(storyboard_doc):
            # #1027 S13: a direction shot edit keeps this storyboard current, so only this
            # frame's own text and sheets can void the draw.
            if await frame_inputs_changed(
                runs, project_id, run_id, direction_id, storyboard_id, shot_id,
                request_parts["prompt"], references,
            ):
                return await fail("invalid_request", SHOT_INPUTS_CHANGED_MESSAGE)
        elif await direction_changed_since(
            runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
        ):
            return await fail("invalid_request", DIRECTION_CHANGED_MESSAGE)

        previous = await runs.get_frame(*ids) or {}
        history = list(previous.get("history") or [])
        if previous.get("imageKey") and previous["imageKey"] != image_key:
            history.append(rc3_storyboard.history_entry(previous))
        await write_frame(
            {
                "status": "done",
                "imageKey": image_key,
                "imageUrl": image_url,
                "imagePrompt": request_parts["prompt"],
                "drawnAt": datetime.now(timezone.utc).isoformat(),
                "history": history,
                "costUsd": call["costUsd"],
                "imageCall": call,
                "latencyMs": latency_ms,
                "error": None,
            }
        )
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "image_key": image_key}

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-FRAME] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")

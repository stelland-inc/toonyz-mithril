"""Direction Analysis generation task handler."""

import json
import logging

from google import genai
from google.genai import types

from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services.firestore import get_job_queue_service, get_storyboard_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"

DIRECTION_ANALYSIS_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "scene_index": {"type": "INTEGER"},
            "clip_index": {"type": "INTEGER"},
            "direction_analysis": {
                "type": "OBJECT",
                "properties": {
                    "archetype_category": {
                        "type": "STRING",
                        "enum": ["action", "general", "dialogue"],
                    },
                    "scene_archetype": {
                        "type": "STRING",
                        "enum": ["pursuit", "duel", "impact", "journey", "atmosphere", "reveal", "confrontation", "interrogation", "negotiation"],
                    },
                    "style_mood": {"type": "STRING"},
                    "dynamic_description": {"type": "STRING"},
                    "static_description": {"type": "STRING"},
                    "audio_notes": {"type": "STRING"},
                },
                "required": ["archetype_category", "scene_archetype", "style_mood", "dynamic_description", "static_description"],
            },
            "sora_video_prompt": {"type": "STRING"},
            "veo_video_prompt": {"type": "STRING"},
        },
        "required": ["scene_index", "clip_index", "direction_analysis", "sora_video_prompt", "veo_video_prompt"],
    },
}

DIRECTION_ANALYSIS_SYSTEM_PROMPT = """당신은 시네마틱 연출 전문가입니다.

씬 아키타입 분류 기준:
- Action: pursuit (쫓기/도주), duel (교차 우위), impact (단일 충돌)
- General: journey (공간 이동), atmosphere (분위기 고정), reveal (숨김→공개)
- Dialogue: confrontation (우위 교차), interrogation (비대칭 추출), negotiation (균형)

카메라 규칙:
- 모든 컷: shot size + camera mode 이중 대비 필수
- Dynamic Description: 샷별 산문, 현재형, 충격 전후 속도 변화 명시
- Static Description: 배경, 소품, 주변 디테일
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 연령 표현 금지

sora/veo 프롬프트 형식:
"Style & Mood: {style_mood} Dynamic Description: {dynamic_description} Static Description: {static_description}"

각 클립에 대해 direction_analysis를 작성하고, 그것을 바탕으로 sora_video_prompt와 veo_video_prompt를 생성하세요.
sora_video_prompt와 veo_video_prompt는 동일한 내용을 영어로 작성하세요."""


def _build_prompt(clips: list[dict]) -> str:
    clips_json = json.dumps(
        [
            {
                "scene_index": c["__scene_index"],
                "clip_index": c["__clip_index"],
                "story": c.get("story", ""),
                "dialogue": c.get("dialogue", ""),
                "videoPrompt": c.get("videoPrompt", ""),
                "imagePrompt": c.get("imagePrompt", ""),
            }
            for c in clips
        ],
        ensure_ascii=False,
        indent=2,
    )
    return f"""{DIRECTION_ANALYSIS_SYSTEM_PROMPT}

분석할 클립 목록 (JSON):
{clips_json}

위 클립 각각에 대해 direction_analysis와 최종 비디오 프롬프트를 JSON 배열로 출력하세요."""


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def process_direction_analysis(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Perform direction analysis on all storyboard clips for a project.

    Pipeline:
    1. PENDING -> GENERATING: Read clips from Firestore, call Gemini batch
    2. Write direction_analysis + sora/veo prompts back to each clip
    3. GENERATING -> COMPLETED

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()
    storyboard_service = get_storyboard_service()

    logger.info(f"[{worker_id}] ========== Starting direction analysis job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[DIRECTION-ANALYSIS] Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    part_index = job.part_index  # None for legacy single-part projects

    # Read all clips — prefer per-part path when part_index is set
    clips = await storyboard_service.get_all_clips(job.project_id, part_index)
    if not clips and part_index is not None:
        # Fallback: flat path (projects migrated before per-part storage)
        clips = await storyboard_service.get_all_clips(job.project_id)
    if not clips:
        await job_queue_service.fail_job(job_id, "invalid_request", "No storyboard clips found", retryable=False)
        return {"job_id": job_id, "status": "failed", "error": "No storyboard clips found"}

    logger.info(f"[DIRECTION-ANALYSIS] Found {len(clips)} clips for project {job.project_id}")

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), 0)

    api_key = _get_api_key(job, custom_api_key)
    prompt = _build_prompt(clips)

    max_retries = 3
    for attempt in range(max_retries):
        try:
            refreshed = await job_queue_service.get_job(job_id)
            if refreshed and refreshed.cancellation_requested:
                await job_queue_service.cancel_job(job_id)
                return {"job_id": job_id, "status": "cancelled"}

            client = genai.Client(api_key=api_key)
            response = await client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DIRECTION_ANALYSIS_SCHEMA,
                    temperature=1.0,
                ),
            )

            raw_text = response.text or ""
            results: list[dict] = json.loads(raw_text)

            # Write back to Firestore
            completed = 0
            for item in results:
                scene_index = item.get("scene_index", 0)
                clip_index = item.get("clip_index", 0)
                da = item.get("direction_analysis", {})
                sora_prompt = item.get("sora_video_prompt", "")
                veo_prompt = item.get("veo_video_prompt", "")

                direction_analysis_doc = {
                    "archetypeCategory": da.get("archetype_category", ""),
                    "sceneArchetype": da.get("scene_archetype", ""),
                    "styleMood": da.get("style_mood", ""),
                    "dynamicDescription": da.get("dynamic_description", ""),
                    "staticDescription": da.get("static_description", ""),
                }
                if da.get("audio_notes"):
                    direction_analysis_doc["audioNotes"] = da["audio_notes"]

                try:
                    await storyboard_service.update_clip_direction_analysis(
                        job.project_id,
                        scene_index,
                        clip_index,
                        direction_analysis_doc,
                        sora_prompt,
                        veo_prompt,
                        part_index=part_index,
                    )
                    completed += 1
                    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), completed)
                except Exception as write_exc:
                    logger.warning(f"[DIRECTION-ANALYSIS] Failed to write clip {scene_index}-{clip_index}: {write_exc}")

            state_machine.transition_to(JobStatus.COMPLETED)
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            logger.info(f"[DIRECTION-ANALYSIS] Job {job_id} completed: {completed}/{len(clips)} clips updated")
            return {"job_id": job_id, "status": "completed", "clips_updated": completed}

        except Exception as exc:
            error_code, retryable = classify_exception(exc)
            logger.warning(f"[DIRECTION-ANALYSIS] Attempt {attempt + 1}/{max_retries} failed: {exc}")

            if attempt < max_retries - 1 and retryable:
                import asyncio
                await asyncio.sleep(2 ** attempt)
                continue

            await job_queue_service.fail_job(job_id, error_code, str(exc), retryable=retryable)
            return {"job_id": job_id, "status": "failed", "error": str(exc)}

    return {"job_id": job_id, "status": "failed", "error": "Max retries exceeded"}

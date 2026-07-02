"""Character labeling generation task handler."""

import logging
import re

from google import genai

from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services import s3 as s3_service
from app.services.credits import get_credits_service, get_text_cost
from app.services.gemini import call_gemini
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"
PROMPT_VERSION = "character-labeling-v1.0.0"


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""


async def check_cancellation(job_id: str) -> None:
    """Raise when a job cancellation has been requested."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for character labeling job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get Gemini API key from task payload or settings fallback."""
    if custom_api_key:
        return custom_api_key

    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def process_character_labeling(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Extract episode characters and emit review-only upsert proposals.

    This job intentionally writes nothing to characterMasters. The generated
    proposal remains attached to the job document for a later approval flow.
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting character labeling job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[CHARACTER-LABELING] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    logger.info(
        f"[CHARACTER-LABELING] Job {job_id} loaded: "
        f"project={job.project_id}, series={job.series_id}, status={job.status}"
    )

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        api_key = _get_api_key(job, custom_api_key)

        state_machine.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job_id, JobStatus.PREPARING, progress=0.1)
        episode_text = await _load_episode_text(job)
        if not episode_text.strip():
            raise VideoJobError.invalid_request("Episode text is empty")

        await check_cancellation(job_id)

        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.35)

        extracted, usage = await _extract_characters_with_gemini(
            episode_text=episode_text,
            series_id=job.series_id or "",
            episode_label=job.episode_label or "",
            api_key=api_key,
        )
        proposals = [_build_upsert_proposal(character, job) for character in extracted]

        try:
            cost = get_text_cost(
                MODEL_NAME,
                usage.prompt_token_count or 0,
                usage.candidates_token_count or 0,
            )
            await get_credits_service().record_credit(
                user_id=job.user_id,
                project_id=job.project_id,
                job_id=job.id,
                job_type=job.type.value,
                provider_id="gemini_text",
                cost_usd=cost,
            )
        except Exception:
            logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        await check_cancellation(job_id)

        state_machine.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job_id, JobStatus.UPLOADING, progress=0.85)

        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            extracted_characters=extracted,
            proposed_upserts=proposals,
        )

        logger.info(
            f"[CHARACTER-LABELING] {job_id} completed with "
            f"{len(extracted)} extracted characters and {len(proposals)} proposals"
        )
        return {
            "job_id": job_id,
            "status": "completed",
            "extracted_count": len(extracted),
            "proposal_count": len(proposals),
        }

    except CancellationRequested:
        logger.info(f"[CHARACTER-LABELING] {job_id} - Job was cancelled")
        await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as exc:
        logger.error(f"[CHARACTER-LABELING] {job_id} - VideoJobError: {exc.code.value} - {exc.message}")
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=exc.code.value,
            error_message=exc.message,
            error_retryable=False,
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "error_code": exc.code.value,
            "error_message": exc.message,
            "retryable": False,
        }

    except Exception as exc:
        logger.exception(f"[CHARACTER-LABELING] {job_id} - Error during processing: {exc}")
        error_info = classify_exception(exc)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=error_info.code.value,
            error_message=str(exc),
            error_retryable=error_info.retryable,
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "error": str(exc),
            "error_code": error_info.code.value,
            "retryable": error_info.retryable,
        }


async def _load_episode_text(job: JobDocument) -> str:
    """Load episode text from the inline payload or an S3 key/ref."""
    if job.character_labeling_text:
        return job.character_labeling_text

    key = job.character_labeling_text_s3_key
    if not key:
        return ""

    download_text = getattr(s3_service, "download_text_object", None)
    if callable(download_text):
        return await download_text(key)

    logger.warning("[CHARACTER-LABELING] download_text_object not found; using fallback S3 download.")
    client = s3_service.get_s3_client()
    response = client.get_object(Bucket=s3_service.settings.videos_bucket, Key=key)
    body = response["Body"].read()
    if isinstance(body, bytes):
        return body.decode("utf-8")
    return str(body)


async def _extract_characters_with_gemini(
    *,
    episode_text: str,
    series_id: str,
    episode_label: str,
    api_key: str,
) -> tuple[list[dict], object]:
    """Call Gemini to extract character sheet-style episode data."""
    client = genai.Client(api_key=api_key)
    prompt = _build_prompt(episode_text, series_id, episode_label)
    result, usage = await call_gemini(
        client,
        prompt,
        _response_schema(),
        max_output_tokens=16384,
        meta={
            "stage": "character_labeling",
            "prompt_version": PROMPT_VERSION,
        },
    )

    characters = result.get("characters", [])
    if not isinstance(characters, list):
        raise ValueError("Gemini returned an invalid characters payload")

    normalized = [_normalize_character(character) for character in characters]
    return normalized, usage


def _build_prompt(episode_text: str, series_id: str, episode_label: str) -> str:
    """Build the extraction prompt from the CharacterSheetGenerator analyze shape."""
    label_line = f"Episode label: {episode_label}" if episode_label else "Episode label: unknown"
    return f"""
You are a story analyst for a creative studio. Read the episode text and extract structured character information for character design and master-data review.

Series ID: {series_id}
{label_line}

For each character, extract:
- name: Character's name. If appearance/clothing changes, use "Name_Situation" format.
- role: one of "protagonist", "antagonist", "supporting", or "minor".
- isProtagonist: true only for the main hero/protagonist.
- age: age or age range if stated or clearly implied.
- gender: gender if stated or clearly implied.
- traits: visual features useful for character art, especially hair, eyes, scars, tattoos, or distinctive features.
- appearance: detailed physical description.
- clothing: attire description with colors, style, and era.
- personality: key traits in 4-5 words.
- backgroundStory: relevant history, occupation, or role in the episode.

Rules:
1. Identify every character who has at least one line of dialogue or is visually/story-relevant to the episode.
2. Do not invent unsupported details. Use empty strings for unknown fields.
3. If a character's appearance changes significantly, create separate entries using "Name_Situation" format.
4. Output JSON only in the requested schema.

Episode Text:
---
{episode_text[:30000]}
---
(Text truncated if too long)
"""


def _response_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "characters": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "name": {"type": "STRING"},
                        "role": {
                            "type": "STRING",
                            "enum": ["protagonist", "antagonist", "supporting", "minor"],
                        },
                        "isProtagonist": {"type": "BOOLEAN"},
                        "age": {"type": "STRING"},
                        "gender": {"type": "STRING"},
                        "traits": {"type": "STRING"},
                        "appearance": {"type": "STRING"},
                        "clothing": {"type": "STRING"},
                        "personality": {"type": "STRING"},
                        "backgroundStory": {"type": "STRING"},
                    },
                    "required": [
                        "name",
                        "role",
                        "isProtagonist",
                        "age",
                        "gender",
                        "traits",
                        "appearance",
                        "clothing",
                        "personality",
                        "backgroundStory",
                    ],
                },
            },
        },
        "required": ["characters"],
    }


def _normalize_character(character: dict) -> dict:
    """Normalize Gemini output to snake_case storage fields."""
    return {
        "name": str(character.get("name") or "").strip(),
        "role": str(character.get("role") or "minor").strip() or "minor",
        "is_protagonist": bool(character.get("isProtagonist") or character.get("is_protagonist") or False),
        "age": str(character.get("age") or "").strip(),
        "gender": str(character.get("gender") or "").strip(),
        "traits": str(character.get("traits") or "").strip(),
        "appearance": str(character.get("appearance") or "").strip(),
        "clothing": str(character.get("clothing") or "").strip(),
        "personality": str(character.get("personality") or "").strip(),
        "background_story": str(character.get("backgroundStory") or character.get("background_story") or "").strip(),
    }


def _build_upsert_proposal(character: dict, job: JobDocument) -> dict:
    """Convert extracted character data into a review-only master/override proposal."""
    character_name = character["name"]
    proposed_character_id = _propose_character_id(character_name)
    fixed_attributes = []
    episode_attributes = []

    for key, category in (
        ("gender", "gender"),
        ("traits", "visual_traits"),
        ("appearance", "appearance"),
        ("personality", "personality"),
        ("background_story", "background_story"),
    ):
        value = character.get(key)
        if value:
            fixed_attributes.append({"category": category, "value": value, "confidence": "ai"})

    for key, category in (("age", "age"), ("clothing", "clothing")):
        value = character.get(key)
        if value:
            episode_attributes.append({"category": category, "value": value, "confidence": "ai"})

    return {
        "character_name": character_name,
        "proposed_character_id": proposed_character_id,
        "match_status": "new",
        "master_patch": {
            "id": proposed_character_id,
            "series_id": job.series_id,
            "name": character_name,
            "aliases": [],
            "role": character.get("role") or "minor",
            "summary": character.get("background_story") or "",
            "fixed_attributes": fixed_attributes,
        },
        "episode_override_patch": {
            "project_id": job.project_id,
            "episode_label": job.episode_label,
            "attributes": episode_attributes,
        },
        "evidence": "Generated from episode text by character_labeling job; requires human review before master import.",
    }


def _propose_character_id(name: str) -> str:
    """Generate a deterministic candidate ID for review."""
    normalized = re.sub(r"[^0-9A-Za-z가-힣]+", "_", name.strip()).strip("_")
    if not normalized:
        normalized = "UNKNOWN"
    return f"C_{normalized.upper()}"

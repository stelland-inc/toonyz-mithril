"""Character labeling generation task handler."""

import asyncio
import logging
import re
from difflib import SequenceMatcher
from typing import Any

from google import genai

from app.config import get_settings
from app.core import character_similarity
from app.core.errors import VideoJobError, classify_exception
from app.core.judge_sampling import should_sample
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services import s3 as s3_service
from app.services.character_embeddings import embed_character_image_from_url
from app.services.credits import get_credits_service, get_text_cost
from app.services.gemini import call_gemini
from app.services.firestore import get_db, get_job_queue_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"
PROMPT_VERSION = "character-labeling-v1.0.0"
MATCH_CONFIRMATION_THRESHOLD = 0.9
MATCH_SUGGESTION_THRESHOLD = 0.68
AMBIGUOUS_DELTA = 0.04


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
        master_characters = await _load_master_characters(job.series_id or "", api_key)

        await check_cancellation(job_id)

        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.35)

        extracted, usage = await _extract_characters_with_gemini(
            episode_text=episode_text,
            series_id=job.series_id or "",
            episode_label=job.episode_label or "",
            api_key=api_key,
        )
        proposals = [
            _build_upsert_proposal(
                character,
                job,
                _resolve_identity(character, master_characters),
            )
            for character in extracted
        ]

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

        # Gate 3 judge (#675) — warn-only, sampled; never gates this job.
        # Sampled here as well as inside the harness (same deterministic function, same
        # job_id) so unsampled jobs never occupy a broker slot.
        try:
            if settings.judge_gate3_enabled and should_sample(job_id, settings.judge_gate3_sample_rate):
                from app.workers.tasks import run_gate3_judge_job
                await run_gate3_judge_job.kiq(job_id)
                logger.info(f"[CHARACTER-LABELING] {job_id} - Dispatched Gate 3 judge task")
        except Exception as _judge_exc:
            logger.warning(
                f"[CHARACTER-LABELING] {job_id} - Failed to dispatch Gate 3 judge task: {_judge_exc}"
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


# Face-embedding identity matching (CR-2) is deferred to the image-input pipeline
# (follow-up: #532). In THIS text-extraction path the episode character is parsed
# from prose and has no image, so the scorer's face term never gets a left-hand
# operand — running the master-side backfill here would spend Gemini embedding calls
# and Firestore writes to cache embeddings that are never compared against anything.
# Keep it gated off until the image pipeline supplies extracted-side crops; the
# scorer (character_similarity.py) and embedding service stay ready behind this flag.
FACE_EMBEDDINGS_ENABLED = False


async def _load_master_characters(series_id: str, api_key: str) -> list[dict[str, Any]]:
    """Load existing master characters for deterministic identity resolution."""
    if not series_id:
        return []

    db = get_db()
    collection = db.collection("characterMasters").document(series_id).collection("characters")
    docs = await collection.get()

    characters: list[dict[str, Any]] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data.setdefault("id", doc.id)
        data["__doc_id"] = doc.id
        characters.append(data)

    logger.info(
        f"[CHARACTER-LABELING] Loaded {len(characters)} master characters for series {series_id}"
    )

    if FACE_EMBEDDINGS_ENABLED:
        await _backfill_face_embeddings(collection, characters, api_key)
    return characters


async def _backfill_face_embeddings(
    collection: Any, characters: list[dict[str, Any]], api_key: str
) -> None:
    """Compute + cache CR-1's face term for masters with a reference image but no
    embedding yet (CR-2). Gated off in the text path (FACE_EMBEDDINGS_ENABLED) — only
    meaningful once an image pipeline also embeds the extracted-side crop (#532).
    Best-effort: a failure here never fails the labeling job — character_similarity.py
    already degrades gracefully when the face term is absent.
    """
    if not api_key:
        return

    pending = [
        character
        for character in characters
        if character.get("referenceImagePath")
        and not (character.get("faceEmbedding") or character.get("face_embedding"))
    ]
    if not pending:
        return

    async def _backfill_one(character: dict[str, Any]) -> None:
        embedding = await embed_character_image_from_url(character["referenceImagePath"], api_key)
        if not embedding:
            return
        character["faceEmbedding"] = embedding
        try:
            await collection.document(character["__doc_id"]).update({"faceEmbedding": embedding})
        except Exception:
            logger.warning(
                "[CHARACTER-LABELING] Failed to persist face embedding for %s",
                character.get("__doc_id"),
                exc_info=True,
            )

    await asyncio.gather(*(_backfill_one(character) for character in pending))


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


def _build_upsert_proposal(character: dict, job: JobDocument, identity_match: dict) -> dict:
    """Convert extracted character data into a review-only master/override proposal."""
    character_name = character["name"]
    matched_character = identity_match.get("matched_character")
    matched_character_id = _get_master_id(matched_character) if matched_character else None
    proposed_character_id = matched_character_id or _propose_character_id(character_name)
    match_status = identity_match["status"]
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

    master_patch = {
        "id": proposed_character_id,
        "series_id": job.series_id,
        "name": character_name,
        "aliases": [],
        "role": character.get("role") or "minor",
        "summary": character.get("background_story") or "",
        "fixed_attributes": fixed_attributes,
    }

    if matched_character:
        master_patch = _build_existing_master_patch(
            matched_character,
            character,
            fixed_attributes,
        )

    return {
        "character_name": character_name,
        "proposed_character_id": proposed_character_id,
        "match_status": match_status,
        "confidence_score": identity_match["confidence_score"],
        "needs_confirmation": identity_match["needs_confirmation"],
        "matched_character_id": matched_character_id,
        "match_reason": identity_match["reason"],
        "candidates": identity_match["candidates"],
        "master_patch": master_patch,
        "episode_override_patch": {
            "project_id": job.project_id,
            "character_id": proposed_character_id,
            "character_name": matched_character.get("name") if matched_character else character_name,
            "episode_label": job.episode_label,
            "attributes": episode_attributes,
        },
        "evidence": "Generated from episode text by character_labeling job; requires human review before master import.",
    }


def _resolve_identity(extracted_character: dict, master_characters: list[dict[str, Any]]) -> dict:
    """Resolve an extracted name against master name + aliases without auto-merging."""
    candidates = _score_identity_candidates(extracted_character, master_characters)
    public_candidates = _public_identity_candidates(candidates)

    if not candidates:
        return {
            "status": "new",
            "confidence_score": 0.0,
            "needs_confirmation": False,
            "reason": "no_master_match",
            "candidates": public_candidates,
            "matched_character": None,
        }

    top = candidates[0]
    tied = [
        candidate
        for candidate in candidates
        if top["score"] - candidate["score"] <= AMBIGUOUS_DELTA
    ]

    if len(tied) > 1:
        return {
            "status": "ambiguous",
            "confidence_score": top["score"],
            "needs_confirmation": True,
            "reason": "multiple_close_matches",
            "candidates": public_candidates,
            "matched_character": None,
        }

    if top["score"] < MATCH_CONFIRMATION_THRESHOLD:
        return {
            "status": "ambiguous",
            "confidence_score": top["score"],
            "needs_confirmation": True,
            "reason": "below_confirmation_threshold",
            "candidates": public_candidates,
            "matched_character": None,
        }

    changed = _has_episode_character_changes(top["character"], top["extracted_character"])
    return {
        "status": "changed" if changed else "unchanged",
        "confidence_score": top["score"],
        "needs_confirmation": False,
        "reason": top["reason"],
        "candidates": public_candidates,
        "matched_character": top["character"],
    }


def _score_identity_candidates(extracted_character: dict, master_characters: list[dict[str, Any]]) -> list[dict]:
    """Score candidates by combining the deterministic name/alias match with the
    appearance similarity scorer (character_similarity.score). Name stays a
    strong prior: an exact/alias match short-circuits to its own score/reason,
    otherwise the higher of name-similarity and appearance-similarity wins —
    so a known character in a new outfit under a different name can still
    reach the reuse band on appearance alone.
    """
    extracted_name = str(extracted_character.get("name") or "")
    normalized_extracted = _normalize_identity_string(extracted_name)

    candidates: list[dict] = []
    for character in master_characters:
        name_candidate = (
            _score_master_character(normalized_extracted, extracted_name, character)
            if normalized_extracted
            else None
        )
        appearance_result = character_similarity.score(extracted_character, character)
        appearance_score = appearance_result["score"]
        name_score = name_candidate["score"] if name_candidate else 0.0

        if name_candidate and name_candidate["score"] >= MATCH_CONFIRMATION_THRESHOLD:
            combined_score = name_candidate["score"]
            matched_on = name_candidate["matched_on"]
            reason = name_candidate["reason"]
        elif appearance_score > name_score:
            combined_score = appearance_score
            matched_on = character.get("name") or ""
            reason = "appearance_match"
        elif name_candidate:
            combined_score = name_candidate["score"]
            matched_on = name_candidate["matched_on"]
            reason = name_candidate["reason"]
        else:
            continue

        if combined_score < MATCH_SUGGESTION_THRESHOLD:
            continue

        candidates.append(
            {
                "character_id": _get_master_id(character),
                "name": character.get("name") or "",
                "matched_on": matched_on,
                "score": combined_score,
                "reason": reason,
                "character": character,
                "extracted_character": extracted_character,
                "breakdown": appearance_result["breakdown"],
            }
        )

    candidates.sort(key=lambda candidate: candidate["score"], reverse=True)
    return candidates


def _public_identity_candidates(candidates: list[dict]) -> list[dict]:
    """Strip internal master/extracted payloads from candidate details."""
    return [
        {
            "character_id": candidate["character_id"],
            "name": candidate["name"],
            "matched_on": candidate["matched_on"],
            "score": candidate["score"],
            "reason": candidate["reason"],
            "breakdown": candidate["breakdown"],
        }
        for candidate in candidates
    ]


def _score_master_character(normalized_extracted: str, extracted_name: str, character: dict[str, Any]) -> dict | None:
    """Return the best deterministic score for one master character."""
    names = [("name", character.get("name") or "")]
    aliases = character.get("aliases") or []
    if isinstance(aliases, list):
        names.extend(("alias", alias) for alias in aliases)

    best: dict | None = None
    for source, raw_value in names:
        value = str(raw_value or "").strip()
        normalized_value = _normalize_identity_string(value)
        if not normalized_value:
            continue

        score, reason = _score_normalized_identity(normalized_extracted, normalized_value, source)
        if best is None or score > best["score"]:
            best = {
                "character_id": _get_master_id(character),
                "name": character.get("name") or "",
                "matched_on": value,
                "score": score,
                "reason": reason,
                "character": character,
            }

    return best


def _score_normalized_identity(extracted: str, candidate: str, source: str) -> tuple[float, str]:
    """Score normalized identity strings. Exact matches are the only auto-resolve path."""
    if extracted == candidate:
        return (1.0, "exact_name_match") if source == "name" else (0.98, "exact_alias_match")

    if extracted in candidate or candidate in extracted:
        shorter = min(len(extracted), len(candidate))
        longer = max(len(extracted), len(candidate))
        containment_score = 0.72 + (shorter / longer) * 0.12
        return min(containment_score, 0.86), f"{source}_partial_match"

    ratio = SequenceMatcher(None, extracted, candidate).ratio()
    return min(ratio * 0.86, 0.86), f"{source}_similarity_match"


def _normalize_identity_string(value: str) -> str:
    """Normalize names/aliases for deterministic matching."""
    lowered = value.casefold().strip()
    return re.sub(r"[^0-9a-z가-힣]+", "", lowered)


def _get_master_id(character: dict[str, Any] | None) -> str | None:
    if not character:
        return None
    value = character.get("id") or character.get("__doc_id")
    return str(value) if value else None


def _has_episode_character_changes(master_character: dict[str, Any], extracted_character: dict) -> bool:
    """Detect whether the extracted episode data proposes any reviewable change."""
    master_role = str(master_character.get("role") or "").strip()
    extracted_role = str(extracted_character.get("role") or "").strip()
    if extracted_role and master_role and extracted_role != master_role:
        return True

    master_summary = str(master_character.get("summary") or "").strip()
    extracted_summary = str(extracted_character.get("background_story") or "").strip()
    if extracted_summary and extracted_summary not in master_summary:
        return True

    master_attributes = master_character.get("fixedAttributes") or master_character.get("fixed_attributes") or []
    master_attribute_text = " ".join(
        str(attribute.get("value") or "")
        for attribute in master_attributes
        if isinstance(attribute, dict)
    )
    for key in ("gender", "traits", "appearance", "personality"):
        value = str(extracted_character.get(key) or "").strip()
        if value and value not in master_attribute_text:
            return True

    return False


def _build_existing_master_patch(
    matched_character: dict[str, Any],
    extracted_character: dict,
    fixed_attributes: list[dict],
) -> dict:
    """Build a review patch for an existing matched master character."""
    return {
        "id": _get_master_id(matched_character),
        "name": matched_character.get("name") or extracted_character.get("name") or "",
        "aliases": matched_character.get("aliases") or [],
        "role": extracted_character.get("role") or matched_character.get("role") or "",
        "summary": extracted_character.get("background_story") or matched_character.get("summary") or "",
        "fixed_attributes": fixed_attributes,
    }


def _propose_character_id(name: str) -> str:
    """Generate a deterministic candidate ID for review."""
    normalized = re.sub(r"[^0-9A-Za-z가-힣]+", "_", name.strip()).strip("_")
    if not normalized:
        normalized = "UNKNOWN"
    return f"C_{normalized.upper()}"

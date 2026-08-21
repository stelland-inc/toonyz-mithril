"""Single-clip TTS preview endpoint.

Moved off the Next.js route `/api/audio/tts/synthesize`, which called ElevenLabs
directly and therefore bypassed both the account-wide concurrency cap and credit
recording. Preview is a seconds-long operation, so it stays a synchronous request
rather than a job type — only the export path needs the queue.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.models.job import AudioTtsPreviewRequest, AudioTtsPreviewResponse
from app.services.s3 import upload_video
from app.services.tts import synthesize_dialogue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio-tts", tags=["audio-tts"])

# Preview usage is recorded under its own job_type so dashboards can separate
# voice auditioning from shipped exports; there is no job document to attach to.
PREVIEW_JOB_TYPE = "audio_tts_preview"

MAX_PREVIEW_CHARS = 5000


@router.post("/preview", response_model=AudioTtsPreviewResponse)
async def preview_dialogue_tts(
    request: AudioTtsPreviewRequest,
    user: AuthenticatedUser,
) -> AudioTtsPreviewResponse:
    """Synthesize one clip's dialogue, upload it, and record the credit spend."""
    settings = get_settings()

    text = request.text.strip()
    if not text or not request.voice_id or not request.project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="project_id, text, and voice_id are required",
        )

    if len(text) > MAX_PREVIEW_CHARS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"text exceeds the {MAX_PREVIEW_CHARS} character preview limit",
        )

    api_key = request.api_key or settings.elevenlabs_api_key
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No ElevenLabs API key available for TTS synthesis",
        )

    try:
        audio_bytes = await synthesize_dialogue(text, request.voice_id, api_key)
    except RuntimeError as exc:
        logger.warning(
            f"[AUDIO-TTS-PREVIEW] Synthesis failed for project "
            f"{request.project_id} s{request.scene_index}c{request.clip_index}: {exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    # voice_id is part of the key so re-previewing a clip with a different voice
    # writes a new object instead of overwriting one CloudFront has already cached.
    s3_file_name = (
        f"projects/{request.project_id}/audio/preview/"
        f"s{request.scene_index}_c{request.clip_index}_{request.voice_id}.mp3"
    )
    audio_url = await upload_video(audio_bytes, s3_file_name, "audio/mpeg")

    await _record_preview_credit(
        user_id=user.uid,
        project_id=request.project_id,
        character_count=len(text),
    )

    logger.info(
        f"[AUDIO-TTS-PREVIEW] user={user.uid} project={request.project_id} "
        f"s{request.scene_index}c{request.clip_index} chars={len(text)}"
    )

    return AudioTtsPreviewResponse(
        s3_file_name=s3_file_name,
        audio_url=audio_url,
        character_count=len(text),
    )


async def _record_preview_credit(
    user_id: str, project_id: str, character_count: int
) -> None:
    """Record preview spend. Never fails the request — the audio already exists."""
    try:
        from app.services.credits import get_credits_service, get_tts_cost

        await get_credits_service().record_credit(
            user_id=user_id,
            project_id=project_id,
            job_id="",
            job_type=PREVIEW_JOB_TYPE,
            provider_id="elevenlabs",
            cost_usd=get_tts_cost(character_count),
            update_job_doc=False,
        )
    except Exception:
        logger.warning(
            f"Failed to record TTS preview credit for project {project_id}",
            exc_info=True,
        )

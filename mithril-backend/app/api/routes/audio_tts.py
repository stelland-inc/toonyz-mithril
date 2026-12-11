"""Single-clip TTS preview endpoint.

Moved off the Next.js route `/api/audio/tts/synthesize`, which called ElevenLabs
directly and therefore bypassed both the account-wide concurrency cap and credit
recording. Preview is a seconds-long operation, so it stays a synchronous request
rather than a job type — only the export path needs the queue.

Phase 0 P0-4h (SR-28): the request's project is checked (``require_project_access``: its owner, or an admin by
``mithrilUsers``) before the provider call, the upload under that project and the spend record; the voice ID, which
becomes part of the upload's key, must be one key segment.

Spend gate A4 (P4h-SW-3): the account's balance is checked (``enforce_spend``, the #1053 spend check; nothing while
``credit_limit_enabled`` is off, admins always pass) for the characters the provider will be sent, after the request's
own checks and before the provider call, the upload and the spend record. A caller's own key is checked too, because
the preview is booked to the caller whichever key it runs on.
"""

import hashlib
import logging
import re

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core.credit_limit import TTS_PREVIEW_JOB_TYPE
from app.core.dialogue import parse_dialogue
from app.models.job import AudioTtsPreviewRequest, AudioTtsPreviewResponse
from app.services.s3 import upload_video
from app.services.tts import synthesize_dialogue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio-tts", tags=["audio-tts"])

# Preview usage is recorded under its own job_type so dashboards can separate
# voice auditioning from shipped exports; there is no job document to attach to.
PREVIEW_JOB_TYPE = TTS_PREVIEW_JOB_TYPE

MAX_PREVIEW_CHARS = 5000

# The provider's voice IDs, as ``app.services.tts`` accepts them (P4b-L2): letters and digits, so one key segment.
_VOICE_ID = re.compile(r"[A-Za-z0-9]{1,64}")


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

    await require_project_access(request.project_id, user)  # Phase 0 P0-4h (SR-28)
    if not _VOICE_ID.fullmatch(request.voice_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="voice_id is malformed")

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

    # Strip the speaker id and acting note — they are metadata, and sending them
    # verbatim made the voice read "C_YOON_TAESEOB_PRESENT [속삭이며]:" out loud.
    parsed = parse_dialogue(text)
    spoken = parsed.text
    # Spend gate A4 (P4h-SW-3): refused (402) when the balance cannot cover what is booked below, before anything is
    # paid, uploaded or booked.
    await enforce_spend(user.uid, PREVIEW_JOB_TYPE, {"dialogue_chars": len(spoken)})

    try:
        audio_bytes = await synthesize_dialogue(spoken, request.voice_id, api_key)
    except RuntimeError as exc:
        logger.warning(
            f"[AUDIO-TTS-PREVIEW] Synthesis failed for project "
            f"{request.project_id} s{request.scene_index}c{request.clip_index}: {exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    # The key covers voice AND a hash of the text, so re-previewing the same clip
    # with a different voice, a different dialogue language, or edited text writes
    # a new object rather than overwriting one CloudFront has already cached.
    # Keying on voice alone silently served the previously cached audio.
    text_digest = hashlib.sha256(spoken.encode("utf-8")).hexdigest()[:12]
    s3_file_name = (
        f"projects/{request.project_id}/audio/preview/"
        f"s{request.scene_index}_c{request.clip_index}_"
        f"{request.voice_id}_{text_digest}.mp3"
    )
    audio_url = await upload_video(audio_bytes, s3_file_name, "audio/mpeg")

    await _record_preview_credit(
        user_id=user.uid,
        project_id=request.project_id,
        character_count=len(spoken),
    )

    logger.info(
        f"[AUDIO-TTS-PREVIEW] user={user.uid} project={request.project_id} "
        f"s{request.scene_index}c{request.clip_index} chars={len(spoken)}"
    )

    return AudioTtsPreviewResponse(
        s3_file_name=s3_file_name,
        audio_url=audio_url,
        character_count=len(spoken),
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

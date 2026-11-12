"""WebnovelTrailer side of the lip-sync stage (#1009 R1-R4, R12, R14).

Glue between `video_generation.py` and the shared `lipsync_dialogue.run_lipsync`. It replaces the
old `_try_attach_revoice_audio` (#799), which shipped Seedance's own voice. Here Seedance renders
with the line in its prompt only to give mouth timing; what ships is the ElevenLabs v3 line warped
onto that timing, or, when the check fails, the clip silent so the #801 mux runs as before.

Gate off (`dialogue_lipsync_enabled`), another provider, or no line: `prepare` returns ``None`` and
the request is untouched, so the submitted request is byte-identical to before.
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.core import lipsync_warp, rc3_dialogue
from app.core.dialogue import parse_dialogue
from app.models.job import JobDocument
from app.services.lipsync_media import FfmpegMedia
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LipsyncParams

logger = logging.getLogger(__name__)

REASON_MULTI_SPEAKER = rc3_dialogue.MULTI_SPEAKER
REASON_LINE_TOO_LONG = rc3_dialogue.LINE_TOO_LONG
REASON_MODERATION = "moderation"


@dataclass
class Prepared:
    """A clip whose request now carries the line, a reference and `generate_audio`."""

    text: str
    voice_id: str
    tag: str
    line: Any            # lipsync_dialogue.LineAudio
    base_prompt: str     # the prompt before the R4 suffix, for the moderation retry


@dataclass
class Skipped:
    """Lip-sync not applied; `status` is what the job records ("skipped", or "fallback")."""

    reason: str
    status: str = "skipped"


def _single_line(raw: str) -> bool:
    return len([ln for ln in raw.splitlines() if ln.strip()]) <= 1


def _has_companion_image(request: Any) -> bool:
    # Seedance rejects an audio reference that stands alone.
    return bool(request.image_url or request.image_end_url or request.reference_video_url)


async def prepare(job: JobDocument, request: Any) -> Prepared | Skipped | None:
    """Attach the R4 suffix, the reference audio and `generate_audio` to `request`.

    ``None`` means lip-sync is not in play at all (nothing recorded on the job). A `Skipped`
    means there was a line but it is shipped the old way, with the reason for the badge.
    """
    settings = get_settings()
    if not settings.dialogue_lipsync_enabled or job.provider_id != "seedance":
        return None
    raw = (job.revoice_dialogue or "").strip()
    if not raw or not job.revoice_voice_id:
        return None
    if request.reference_audio_url:  # a restyle job already carries its own audio
        return None
    if not _single_line(raw):  # R12: one speaker only
        return Skipped(REASON_MULTI_SPEAKER)
    if not _has_companion_image(request):
        return None

    parsed = parse_dialogue(raw)
    text = parsed.text.strip()
    api_key = settings.elevenlabs_api_key
    if not text:
        return None
    if not api_key:
        return Skipped(rc3_lipsync.REASON_NO_KEY)

    from app.core.dialogue_mux import record_tts_credit

    async def book(characters: int) -> None:
        await record_tts_credit(job, characters)

    tag = lipsync_warp.delivery_tag(job.revoice_delivery, parsed.emotion)
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            line = await rc3_lipsync.v3_line(
                job.project_id, text, job.revoice_voice_id, tag, api_key, book
            )
            line_sec = max((w["end"] for w in line.words), default=0.0)
            # The line must fit before anything is paid on Seedance (same rule as RC3, R17).
            fits = rc3_dialogue.fits_duration(
                line_sec, float(job.duration), settings.lipsync_stretch_max
            )
            if not fits:
                return Skipped(REASON_LINE_TOO_LONG)
            reference_url = await rc3_lipsync.reference_url(
                job.project_id, text, job.revoice_voice_id, api_key, tmpdir, FfmpegMedia(), book
            )
    except Exception:
        logger.warning(f"[{job.id}] lip-sync setup failed, shipping the clip silent", exc_info=True)
        return Skipped(rc3_lipsync.REASON_PREPARE_FAILED)

    prepared = Prepared(text, job.revoice_voice_id, tag, line, request.prompt)
    apply(request, prepared, reference_url)
    return prepared


def apply(request: Any, prepared: Prepared, reference_url: str) -> None:
    request.prompt = lipsync_warp.speak_prompt(prepared.base_prompt, prepared.text)
    request.reference_audio_url = reference_url
    request.generate_audio = True
    request.send_reference_audio = True


def revert(request: Any, prepared: Prepared) -> None:
    """Back to the plain silent request (the provider refused the audio)."""
    request.prompt = prepared.base_prompt
    request.reference_audio_url = None
    request.generate_audio = False
    request.send_reference_audio = False


def params_for(prepared: Prepared, tmpdir: str, label: str) -> LipsyncParams:
    return rc3_lipsync.params_for(
        rc3_lipsync.Prepared(
            prepared.text, "", [], prepared.voice_id, prepared.tag, prepared.line, ""
        ),
        tmpdir,
        label,
    )


def job_fields(
    *,
    status: str,
    reason: str | None = None,
    attempts: list[dict] | None = None,
    raw_s3_file_name: str | None = None,
    report_key: str | None = None,
) -> dict[str, Any]:
    """Fields for the job's COMPLETED update. `revoice_applied` is true only on a pass (R2)."""
    fields: dict[str, Any] = {
        "revoice_applied": status == "applied",
        "lipsync_status": status,
        "lipsync_reason": reason,
        "lipsync_attempts": attempts or [],
    }
    if raw_s3_file_name:
        fields["seedance_raw_s3_file_name"] = raw_s3_file_name
    if report_key:
        fields["lipsync_report_s3_key"] = report_key
    return fields

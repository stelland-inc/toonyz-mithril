"""A rejected ElevenLabs key and a clip that ships without voice are reported as such.

Test run 2026-11-13: the key returned 401 invalid_api_key, every clip was recorded as
`prepare_failed`, the plain mux called ElevenLabs again with the same key and failed, the audio
was stripped, and the card still read "Plain audio (lip-sync skipped)".
"""

import pytest

from app.workers.handlers import rc3_lipsync
from app.workers.handlers.rc3_lipsync import Skipped
from tests.test_rc3_clip_handler import env  # noqa: F401  (fixture)
from tests.test_rc3_clip_lipsync import PREPARED, lip, off_screen  # noqa: F401  (fixture)
from tests.test_rc3_lipsync_tts_booking import _prepare, tts  # noqa: F401  (fixture)


@pytest.mark.parametrize(
    "message,expected",
    [
        ('ElevenLabs TTS error 401: {"detail":{"status":"invalid_api_key"}}', True),
        ("ElevenLabs TTS error 403: forbidden", True),
        ("Unauthorized", True),
        ("ElevenLabs TTS error 500: upstream", False),
        ("timeout", False),
    ],
)
def test_is_auth_error(message, expected):
    assert rc3_lipsync.is_auth_error(RuntimeError(message)) is expected


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_rejected_key_skips_without_a_line(tts, tmp_path, monkeypatch):  # noqa: F811
    async def rejected(*a, **k):
        raise RuntimeError('ElevenLabs TTS error 401: {"detail":{"status":"invalid_api_key"}}')

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", rejected)
    out = await _prepare(tts, tmp=str(tmp_path))

    assert isinstance(out, Skipped)
    assert out.reason == rc3_lipsync.REASON_AUTH_FAILED
    assert out.text is None and out.voice_id is None  # no second call with the same key


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_any_other_prepare_error_leaves_no_line_to_lay(tts, tmp_path, monkeypatch):  # noqa: F811
    """Owner decision R1: a take that could not be made carries no text or voice, so no other model reads it."""

    async def broken(*a, **k):
        raise RuntimeError("ElevenLabs TTS error 500: upstream")

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", broken)
    out = await _prepare(tts, tmp=str(tmp_path))

    assert isinstance(out, Skipped) and out.reason == rc3_lipsync.REASON_PREPARE_FAILED
    assert (out.text, out.voice_id, out.take, out.error) == (None, None, None, "RuntimeError")



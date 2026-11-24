"""#1009: the RC3 voice comes from the speaker's glossary gender (fail-open)."""

import pytest

from app.core.voice_assignment import DEFAULT_VOICE_POOL
from app.workers.handlers import rc3_lipsync

FEMALE = {v["id"] for v in DEFAULT_VOICE_POOL if v["gender"] == "female"}
GLOSSARY = {
    "glossary": [
        {"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "C_ELISA_PRESENT", "gender": "female"}]}
    ]
}


class FakeService:
    def __init__(self, doc=None, error=None):
        self.doc, self.error, self.calls = doc, error, []

    async def get_data(self, project_id):
        self.calls.append(project_id)
        if self.error:
            raise self.error
        return self.doc


def use(monkeypatch, service):
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: service)


@pytest.mark.asyncio
async def test_gender_comes_from_the_project_glossary(monkeypatch):
    service = FakeService(GLOSSARY)
    use(monkeypatch, service)
    assert await rc3_lipsync.speaker_gender("p1", "C_ELISA_PRESENT") == "female"
    assert service.calls == ["p1"]


@pytest.mark.asyncio
async def test_speaker_missing_from_the_glossary_has_no_gender(monkeypatch):
    use(monkeypatch, FakeService(GLOSSARY))
    assert await rc3_lipsync.speaker_gender("p1", "C_NOBODY") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("service", [FakeService(None), FakeService(error=RuntimeError("down"))])
async def test_no_glossary_or_a_read_error_falls_back_to_no_gender(monkeypatch, service):
    use(monkeypatch, service)
    assert await rc3_lipsync.speaker_gender("p1", "C_ELISA_PRESENT") is None


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_picks_a_female_voice_for_a_female_speaker(monkeypatch):
    use(monkeypatch, FakeService(GLOSSARY))
    seen = {}

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **_):
        seen["voice_id"] = voice_id
        raise RuntimeError("stop after the voice is chosen")

    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync.get_settings(), "elevenlabs_api_key", "key", raising=False)
    plan_job = {"job_id": "VJ-S02_SH05", "shot_ids": ["S02_SH05"]}
    direction = {"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1"]}]}}
    script = {"scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "안돼", "actor_refs": ["C_ELISA_PRESENT"]}]}]}
    out = await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job=plan_job, direction_doc=direction, script=script,
        duration_sec=5, tmpdir=".", media=None,
    )
    assert seen["voice_id"] in FEMALE
    # Owner decision R1: a failed take carries no voice or text, so nothing can read the line with another model.
    assert out.reason == rc3_lipsync.REASON_PREPARE_FAILED and out.voice_id is None and out.text is None

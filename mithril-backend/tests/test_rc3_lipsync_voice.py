"""#1009 / #1033: the RC3 voice: the PD's pick, else automatic by gender (fail-open)."""

import pytest

from app.core import rc3_voices
from app.core.voice_assignment import DEFAULT_VOICE_POOL
from app.workers.handlers import rc3_lipsync

FEMALE = {v["id"] for v in rc3_voices.character_voices("female")}
# Owner decision 2026-11-24 (merge of integration/rc4-redesign): on the RC4 path, with no PD pick, the starting voice
# comes from integration/rc4-redesign's pool, as before the merge.
FEMALE_POOL = {v["id"] for v in DEFAULT_VOICE_POOL if v["gender"] == "female"}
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


class FakeRuns:
    def __init__(self, picks=None, props=None, error=None):
        self.picks, self.props, self.error, self.calls = picks or {}, props or [], error, 0

    async def get_rc3_voice_picks(self, project_id):
        self.calls += 1
        if self.error:
            raise self.error
        return self.picks

    async def list_character_props(self, project_id):
        return self.props


def use(monkeypatch, service, runs=None):
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: service)
    runs = runs or FakeRuns()
    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: runs)
    return runs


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
    assert seen["voice_id"] in FEMALE_POOL
    # Owner decision R1: a failed take carries no voice or text, so nothing can read the line with another model.
    assert out.reason == rc3_lipsync.REASON_PREPARE_FAILED and out.voice_id is None and out.text is None


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_prepare_1030_picks_a_female_voice_and_keeps_it_on_failure(monkeypatch):
    """The #1030 default path (no RC4 audio switch): the voice comes from the #1033 list."""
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
    assert out.reason == rc3_lipsync.REASON_PREPARE_FAILED and out.voice_id == seen["voice_id"]


def _found(*speakers):
    return {
        "mode": "mux",
        "speaker": None,
        "lines": [{"beat_id": f"B{i}", "text": "안돼", "speaker": sp} for i, sp in enumerate(speakers)],
    }


@pytest.mark.asyncio
async def test_a_pd_pick_wins_over_gender_and_is_read_once(monkeypatch):
    pick = rc3_voices.character_voices("male")[0]["id"]
    runs = use(monkeypatch, FakeService(GLOSSARY), FakeRuns(picks={"C_ELISA_PRESENT": pick}))
    lines = await rc3_lipsync.voiced_lines("p1", _found("C_ELISA_PRESENT", "C_ELISA_PRESENT"))
    assert [line.voice_id for line in lines] == [pick, pick]
    assert runs.calls == 1


@pytest.mark.asyncio
async def test_description_cue_decides_the_gender_when_the_glossary_has_none(monkeypatch):
    use(
        monkeypatch,
        FakeService({"glossary": [{"variants": [{"id": "C_A_PRESENT"}]}]}),
        FakeRuns(props=[{"name": "C_A_PRESENT", "description": "20대 여성"}]),
    )
    (line,) = await rc3_lipsync.voiced_lines("p1", _found("C_A_PRESENT"))
    assert line.voice_id == rc3_voices.automatic_voice("C_A_PRESENT", "female")


@pytest.mark.asyncio
async def test_glossary_variant_description_is_the_fallback_when_there_is_no_prop(monkeypatch):
    glossary = {"glossary": [{"variants": [{"id": "C_A_PRESENT", "description": "소년"}]}]}
    use(monkeypatch, FakeService(glossary))
    (line,) = await rc3_lipsync.voiced_lines("p1", _found("C_A_PRESENT"))
    assert line.voice_id == rc3_voices.automatic_voice("C_A_PRESENT", "male")


@pytest.mark.asyncio
async def test_unknown_speaker_gets_the_narrator_and_no_character_does(monkeypatch):
    use(monkeypatch, FakeService(None))
    lines = await rc3_lipsync.voiced_lines("p1", _found(None, "?", "C_A_PRESENT"))
    assert [line.voice_id for line in lines[:2]] == [rc3_voices.NARRATOR_VOICE_ID] * 2
    assert lines[2].voice_id != rc3_voices.NARRATOR_VOICE_ID


@pytest.mark.asyncio
async def test_failed_reads_fall_back_to_the_automatic_voice(monkeypatch):
    use(monkeypatch, FakeService(error=RuntimeError("down")), FakeRuns(error=RuntimeError("down")))
    (line,) = await rc3_lipsync.voiced_lines("p1", _found("C_A_PRESENT"))
    assert line.voice_id == rc3_voices.automatic_voice("C_A_PRESENT")


@pytest.mark.asyncio
async def test_the_health_check_runs_once_per_utc_day_and_only_with_a_key(monkeypatch):
    import asyncio
    from datetime import UTC, datetime

    ran = []

    async def fake_check(api_key, client=None):
        ran.append(api_key)
        return ["Jason: missing on the account"]

    monkeypatch.setattr(rc3_voices, "check_rc3_voices", fake_check)
    monkeypatch.setattr(rc3_lipsync, "_voice_check_day", None)
    monkeypatch.setattr(rc3_lipsync, "_voice_check_tasks", set())
    settings = rc3_lipsync.get_settings()
    day1, day2 = datetime(2026, 11, 18, 23, 0, tzinfo=UTC), datetime(2026, 11, 19, 0, 1, tzinfo=UTC)

    monkeypatch.setattr(settings, "elevenlabs_api_key", "", raising=False)
    assert rc3_lipsync.maybe_check_voices(day1) is False

    monkeypatch.setattr(settings, "elevenlabs_api_key", "key", raising=False)
    assert rc3_lipsync.maybe_check_voices(day1) is True
    assert rc3_lipsync.maybe_check_voices(day1) is False
    assert rc3_lipsync.maybe_check_voices(day2) is True
    await asyncio.gather(*rc3_lipsync._voice_check_tasks)
    assert ran == ["key", "key"]

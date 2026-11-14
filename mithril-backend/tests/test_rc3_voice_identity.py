"""Audit P1.6 (VOX-T18..T20, VOX-T25 in code): voice identity enforced; re-voice without a render.

A Bible error fell through to a hash into English premade voices, so one character could speak in
two voices; a clip that shipped without its voice could only be rendered again. No provider is
called here.
"""

import pytest

from app.core import rc3_profiles
from app.core import rc3_voice_identity as identity
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_lipsync, rc3_voices
from app.workers.handlers import rc3_video_request_generation as plan_handler
from app.workers.handlers.rc3_voices import Choice
from tests.test_audio_v5 import done_clip, revoice_env
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import lip  # noqa: F401
from tests.test_rc3_video_request_handler import _process, generation_reply
from tests.test_rc3_video_request_handler import env as plan_env  # noqa: F401


def profile(status="draft", version=3, voice="v-narin"):
    return {"characterKey": "name:narin", "docId": "d1", "version": version, "status": status,
            "voice": {"providerVoiceId": voice}}


# --- who may speak ------------------------------------------------------------------------------

def test_the_speakers_are_every_known_speaker_of_a_dialogue_beat():
    script = {"scenes": [{"beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["P1"]},
        {"beat_id": "B2", "kind": "action", "actor_refs": ["P2"]},
        {"beat_id": "B3", "kind": "dialogue", "actor_refs": ["P1", "P2"]},
        {"beat_id": "B4", "kind": "dialogue", "actor_refs": ["P3"]},
    ]}]}
    direction = {"shots": [{"primary_beat_ids": ["B1", "B2", "B3"]}, {"primary_beat_ids": ["B4", "B1"]}]}
    assert identity.speakers(direction, script) == ["P1", "P3"]


def test_only_an_approved_or_acknowledged_voice_may_speak():
    """VOX-T18 (in code)."""
    ack = {"name:narin": {"version": 3}}
    assert identity.status(profile("approved"), None) == "approved"
    assert identity.status(profile(), ack) == "acknowledged"
    assert identity.status(profile(version=4), ack) == "draft"  # changed since the PD heard it
    assert identity.status(profile(voice=None), ack) == "missing" and identity.status(None, ack) == "missing"
    blocked = identity.gate({"P1": profile(version=4), "P2": profile("approved"), "P3": None}, ack)
    assert [(b["speaker"], b["status"]) for b in blocked] == [("P1", "draft"), ("P3", "missing")]


@pytest.mark.asyncio
async def test_there_is_no_fallback_when_identity_is_enforced(monkeypatch):
    """VOX-T19 (in code): a Bible error no longer falls through to the hashed voice."""
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(settings, "rc3_voice_identity_enabled", True)
    choice = {"value": None}

    async def resolve(project_id, speaker):
        return choice["value"]

    monkeypatch.setattr(rc3_voices, "resolve", resolve)
    with pytest.raises(identity.VoiceNotAllowedError):
        await rc3_lipsync.choose_voice("p", "P1", "female", "hashed")
    choice["value"] = Choice("v-narin", {"key": "name:narin", "version": 3, "status": "draft"})
    with pytest.raises(identity.VoiceNotAllowedError):
        await rc3_lipsync.choose_voice("p", "P1", "female", "hashed")
    assert await rc3_lipsync.choose_voice("p", "P1", "female", "hashed", {"name:narin": {"version": 3}}) == (
        "v-narin", choice["value"].profile)
    choice["value"] = Choice("v-narin", {"key": "name:narin", "version": 3, "status": "approved"})
    assert (await rc3_lipsync.choose_voice("p", "P1", "female", "hashed"))[0] == "v-narin"
    monkeypatch.setattr(settings, "rc3_voice_identity_enabled", False)
    choice["value"] = None
    assert (await rc3_lipsync.choose_voice("p", "P1", "female", "hashed"))[0] == "hashed"


# --- the plan gate ------------------------------------------------------------------------------

@pytest.fixture
def gated(plan_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plan_handler.settings, "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(plan_handler.settings, "rc3_voice_identity_enabled", True)
    found = {"P1": profile()}

    async def lookup(project_id, speakers):
        return {s: found.get(s) for s in speakers}

    monkeypatch.setattr(rc3_voices, "lookup", lookup)
    plan_env.found = found
    return plan_env


@pytest.mark.asyncio
async def test_a_plan_with_an_unapproved_voice_is_refused_before_any_call(gated):
    """VOX-T20 (in code)."""
    result = await _process(gated, [generation_reply()])
    doc = gated.runs.doc
    assert result["status"] == "failed" and doc["status"] == "failed" and "VOICE_NOT_APPROVED" in doc["planChecks"]
    assert doc["voiceGate"]["blocked"][0]["speaker"] == "P1" and gated.provider.calls == []


@pytest.mark.asyncio
async def test_an_acknowledged_draft_or_a_silent_draft_passes(gated):
    gated.runs.run["voiceAcknowledged"] = {"name:narin": {"version": 3}}
    await _process(gated, [generation_reply()])
    assert "VOICE_NOT_APPROVED" not in gated.runs.doc["planChecks"]
    assert gated.runs.doc["voiceAcknowledged"] == {"name:narin": {"version": 3}}

    gated.runs.run["voiceAcknowledged"] = {}
    gated.runs.doc = {"status": "running", "budgetUsd": 20, "aspectRatio": "16:9", "frameAspectRatio": "16:9",
                      "audioMode": "silent_draft"}
    await _process(gated, [generation_reply()])
    assert "VOICE_NOT_APPROVED" not in gated.runs.doc["planChecks"] and "voiceGate" not in gated.runs.doc


# --- re-voice without a render ------------------------------------------------------------------

def test_a_clip_that_shipped_silent_is_its_own_render():
    """VOX-T25 (in code)."""
    silent = {"status": "done", "videoKey": "v.mp4", "dialogueAudio": None}
    assert identity.revoice_source(silent, silent_ok=True) == "v.mp4"
    assert identity.revoice_source(silent, silent_ok=False) is None
    assert identity.revoice_source({**silent, "dialogueAudio": "voice"}, silent_ok=True) is None
    assert identity.revoice_source({**silent, "rawVideoKey": "raw.mp4"}, silent_ok=False) == "raw.mp4"
    assert identity.revoice_source({**silent, "status": "failed"}, silent_ok=True) is None


@pytest.mark.asyncio
async def test_a_silent_clip_is_re_voiced_over_its_own_video_without_seedance(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(clip_handler.settings, "rc3_voice_identity_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_closed_mouth_lead_sec", 0.3)
    silent = done_clip(rawVideoKey=None, lipsyncReportKey=None, lipsyncStatus=None, dialogueAudio=None)
    downloads = revoice_env(lip, monkeypatch, silent)

    async def placed(path, beats, onset, transcribe):
        return [{"beatId": "B2", "startSec": onset, "endSec": onset + 0.9}]

    monkeypatch.setattr(clip_handler.rc3_lipsync, "placed_timing", placed)
    out = await clip_handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert out["status"] == "completed" and FakeSeedance.instances == []
    assert downloads == ["old.mp4"] and lip.fakes.mux_calls[-1]["delay_sec"] == 0.3
    assert clip["dialogueAudio"] == "voice" and clip["rawVideoKey"] == "old.mp4"
    assert clip["revoice"]["fromShipped"] is True and clip["history"][-1]["costUsd"] == 0.0


def test_voice_identity_and_re_voice_are_in_rc3_v2_only():
    v2 = rc3_profiles.PROFILES["rc3.v2"]
    assert v2["rc3_voice_identity_enabled"] and v2["rc3_voice_bible_enabled"] and v2["rc3_revoice_enabled"]
    assert "rc3_voice_identity_enabled" not in rc3_profiles.PROFILES["rc3.v1"]

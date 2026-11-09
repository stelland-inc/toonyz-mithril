"""Voice assignment parity with `src/utils/voiceAssignment.ts` (#1009)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import voice_assignment as va

FIXTURE = Path(__file__).parent / "fixtures" / "voice_assignment_parity.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _default_pool(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_VOICE_POOL", raising=False)
    monkeypatch.delenv("NEXT_PUBLIC_ELEVENLABS_VOICE_POOL", raising=False)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] or "<empty>" for c in CASES])
def test_matches_the_typescript_hash(case):
    # The fixture was computed by assignVoiceToCharacter; src/utils/__tests__ asserts the
    # same table, so changing either side alone turns one of the two red.
    assert va.assign_voice_to_character(case["id"]) == case["voiceId"]


def test_pool_is_the_same_ten_voices_in_the_same_order():
    assert [v["id"] for v in va.DEFAULT_VOICE_POOL][:2] == [
        "21m00Tcm4TlvDq8ikWAM",
        "29vD33N1CtxCmqQRPOHJ",
    ]
    assert len(va.DEFAULT_VOICE_POOL) == 10


def test_env_pool_override_and_malformed_fallback(monkeypatch):
    custom = [{"id": "X1", "name": "One"}, {"id": "X2", "name": "Two"}]
    monkeypatch.setenv("ELEVENLABS_VOICE_POOL", json.dumps(custom))
    assert va.load_voice_pool() == custom
    assert va.assign_voice_to_character("a") in {"X1", "X2"}
    for bad in ("not json", "[]", '[{"id": 1, "name": "x"}]', '{"id": "x"}'):
        monkeypatch.setenv("ELEVENLABS_VOICE_POOL", bad)
        assert va.load_voice_pool() == va.DEFAULT_VOICE_POOL


def test_voice_for_speaker_skips_unknown_and_empty():
    assert va.voice_for_speaker("?") is None
    assert va.voice_for_speaker("") is None
    assert va.voice_for_speaker("  ") is None


def test_voice_for_speaker_override_wins_then_hash():
    assert va.voice_for_speaker("C_ELISA_PRESENT") == "CYw3kZ02Hs0563khs1Fj"
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_ELISA_PRESENT": "mine"}) == "mine"
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_LEON_PRESENT": "mine"}) == "CYw3kZ02Hs0563khs1Fj"


def test_era_variants_get_their_own_voice_for_now():
    # Documented limitation: the key is the exact ID. Pin it so a later normalisation is a
    # deliberate change, not a surprise.
    a, b = va.voice_for_speaker("C_LEON_PRESENT"), va.voice_for_speaker("C_LEON_YOUNG")
    assert a != b

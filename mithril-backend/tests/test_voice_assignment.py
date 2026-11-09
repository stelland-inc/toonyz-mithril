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


# ---- gender-aware pick (#1009 R13) --------------------------------------------------------

FEMALE = {v["id"] for v in va.DEFAULT_VOICE_POOL if v["gender"] == "female"}
MALE = {v["id"] for v in va.DEFAULT_VOICE_POOL if v["gender"] == "male"}

GLOSSARY = [
    {"name": "엘리사", "type": "CHARACTER", "variants": [
        {"id": "C_ELISA_PRESENT", "gender": "female"}, {"id": "C_ELISA_YOUNG", "gender": "Female "}]},
    {"name": "카이든", "type": "CHARACTER", "variants": [{"id": "C_KAIDEN_PRESENT", "gender": "male"}]},
    {"name": "미상", "type": "CHARACTER", "variants": [{"id": "C_X", "gender": ""}, {"id": "C_Y"}, {"id": "C_Z", "gender": "other"}]},
    {"name": "검", "type": "ITEM", "variants": [{"id": "I_SWORD"}]},
    "junk",
    {"name": "bad", "variants": ["junk", {"gender": "male"}]},
]


def test_glossary_genders_reads_known_values_only():
    assert va.glossary_genders(GLOSSARY) == {
        "C_ELISA_PRESENT": "female",
        "C_ELISA_YOUNG": "female",
        "C_KAIDEN_PRESENT": "male",
    }
    assert va.glossary_genders(None) == {}
    assert va.glossary_genders({"not": "a list"}) == {}


@pytest.mark.parametrize("speaker", ["C_ELISA_PRESENT", "C_LEON_PRESENT", "C_SUARE_PRESENT", "C_A", "C_B", "C_C"])
def test_a_known_gender_never_gets_the_other_gendered_voice(speaker):
    assert va.voice_for_speaker(speaker, gender="female") in FEMALE
    assert va.voice_for_speaker(speaker, gender="male") in MALE


def test_gendered_pick_is_deterministic():
    assert va.voice_for_speaker("C_ELISA_PRESENT", gender="female") == va.voice_for_speaker(
        "C_ELISA_PRESENT", gender="female"
    )


def test_unknown_or_missing_gender_is_exactly_the_old_pick():
    for gender in (None, "", "other"):
        assert va.voice_for_speaker("C_ELISA_PRESENT", gender=gender) == "CYw3kZ02Hs0563khs1Fj"


def test_override_still_beats_gender():
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_ELISA_PRESENT": "mine"}, gender="female") == "mine"


def test_a_pool_without_gender_data_behaves_as_before():
    pool = [{"id": "X1", "name": "One"}, {"id": "X2", "name": "Two"}]
    assert va.pool_for_gender(pool, "female") == pool
    assert va.voice_for_speaker("a", pool=pool, gender="female") in {"X1", "X2"}


def test_unknown_speaker_still_skips_with_a_gender():
    assert va.voice_for_speaker("?", gender="female") is None

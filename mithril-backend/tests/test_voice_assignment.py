"""Voice assignment parity with `src/utils/voiceAssignment.ts` (#1009)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import rc3_voices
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


def test_the_pool_is_the_korean_list_without_its_narrator():
    listed = rc3_voices.character_voices()
    assert [(v["id"], v["name"], v["gender"], v["group"]) for v in va.DEFAULT_VOICE_POOL] == [
        (v["id"], v["name"], v["gender"], v["group"]) for v in listed]
    assert len(va.DEFAULT_VOICE_POOL) == 12
    assert rc3_voices.NARRATOR_VOICE_ID not in {v["id"] for v in va.DEFAULT_VOICE_POOL}
    assert not set(va.RETIRED_VOICES) & {v["id"] for v in va.DEFAULT_VOICE_POOL}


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


ELISA = va.voice_for_speaker("C_ELISA_PRESENT")


def test_voice_for_speaker_override_wins_then_hash():
    assert ELISA in {v["id"] for v in va.DEFAULT_VOICE_POOL if v["group"] != "older"}
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_ELISA_PRESENT": "mine"}) == "mine"
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_LEON_PRESENT": "mine"}) == ELISA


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


def test_unknown_or_missing_gender_picks_from_both():
    for gender in (None, "", "other"):
        assert va.voice_for_speaker("C_ELISA_PRESENT", gender=gender) == ELISA


def test_override_still_beats_gender():
    assert va.voice_for_speaker("C_ELISA_PRESENT", {"C_ELISA_PRESENT": "mine"}, gender="female") == "mine"


def test_a_pool_without_gender_data_behaves_as_before():
    pool = [{"id": "X1", "name": "One"}, {"id": "X2", "name": "Two"}]
    assert va.pool_for_gender(pool, "female") == pool
    assert va.voice_for_speaker("a", pool=pool, gender="female") in {"X1", "X2"}


def test_unknown_speaker_still_skips_with_a_gender():
    assert va.voice_for_speaker("?", gender="female") is None


# ---- age (owner 2026-12-31) ---------------------------------------------------------------

GROUP = {v["id"]: v["group"] for v in va.DEFAULT_VOICE_POOL}
NAMES = ["은호", "나린", "Elisa", "Leon", "민서", "Guard", "할머니", "C_X"]


@pytest.mark.parametrize("gender", ["female", "male"])
@pytest.mark.parametrize(("age", "group"), [
    ("young_child", "young"), ("pre_teen", "young"), ("teenager", "young"), ("young_adult", "young"),
    ("middle_aged", "middle"), ("elderly", "older")])
def test_every_name_gets_a_voice_of_its_gender_and_age(gender, age, group):
    for name in NAMES:
        for voice in (va.pick_voice(name, gender, set(), age=age), va.voice_for_speaker(name, gender=gender, age=age)):
            assert GROUP[voice] == group
            assert voice in (FEMALE if gender == "female" else MALE)


@pytest.mark.parametrize("age", [None, "", "ancient"])
def test_an_unknown_age_never_gets_an_old_voice(age):
    for name in NAMES:
        for gender in ("female", "male", None):
            assert GROUP[va.pick_voice(name, gender, set(), age=age)] != "older"
            assert GROUP[va.voice_for_speaker(name, gender=gender, age=age)] != "older"


def test_people_of_one_age_share_no_voice_while_the_gender_has_one_left():
    used: set[str] = set()
    groups = []
    for i in range(len(MALE)):
        voice = va.pick_voice(f"남자 {i}", "male", used, age="young_adult")
        assert voice in MALE and voice not in used
        used.add(voice)
        groups.append(GROUP[voice])
    assert groups == sorted(groups, key=["young", "middle", "older"].index)  # the nearest age group first
    assert GROUP[va.pick_voice("하나 더", "male", used, age="young_adult")] == "young"  # all taken: a shared young one


def test_the_old_premades_are_retired_unless_this_server_offers_them(monkeypatch):
    assert va.is_retired_voice("29vD33N1CtxCmqQRPOHJ")
    assert not va.is_retired_voice(va.DEFAULT_VOICE_POOL[0]["id"])
    assert not va.is_retired_voice("a-designed-voice") and not va.is_retired_voice(None)
    monkeypatch.setenv("ELEVENLABS_VOICE_POOL", json.dumps([{"id": "29vD33N1CtxCmqQRPOHJ", "name": "Drew"}]))
    assert not va.is_retired_voice("29vD33N1CtxCmqQRPOHJ")

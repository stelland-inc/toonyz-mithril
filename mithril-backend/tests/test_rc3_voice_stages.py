"""VS (owner decisions VS-1..VS-9, 2026-11-19): one Voice Bible profile per life stage.

Synthetic characters only. The shape mirrors the sandbox case that started this: a character with a
pre-teen variant, a young-adult variant, and a base profile that already saw every variant id plus
one id the glossary no longer has.
"""

import pytest

from app.core import rc3_voice_identity, voice_bible
from app.workers.handlers import rc3_voices
from tests.test_rc3_voice_bible import AT, Store, profile, wire

GLOSSARY = [
    {
        "type": "CHARACTER",
        "name": "하나",
        "role": "main",
        "variants": [
            {"id": "C_HANA_CHILD_DREAM", "gender": "female", "ageCategory": "pre_teen"},
            {"id": "C_HANA_PRESENT", "gender": "female", "ageCategory": "young_adult"},
        ],
    },
    {
        "type": "CHARACTER",
        "name": "도윤",
        "role": "main",
        "variants": [
            {"id": "C_DOYUN_YOUNG", "gender": "male", "ageCategory": "teenager"},
            {"id": "C_DOYUN_PRESENT", "gender": "male"},
        ],
    },
    {"type": "CHARACTER", "name": "민", "role": "supporting", "variants": [{"id": "C_MIN", "gender": "male"}]},
]
HANA = GLOSSARY[0]
MASTERS = [{"id": "M1", "name": "하나", "aliases": [], "voiceId": "voice-master-hana"}]


def stages_on(monkeypatch, on=True):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", on)


def legacy_base():
    """The profile seeded before VS: one per character, holding every variant id it has seen."""
    return {
        **profile("name:하나", "voice-old"),
        "variantIds": ["C_HANA_CHILD", "C_HANA_PRESENT", "C_HANA_CHILD_DREAM"],
        "names": ["하나"],
    }


# --- pure --------------------------------------------------------------------------------------


def test_stages_follow_the_glossary_age_youngest_first():
    assert voice_bible.stages(HANA) == ["pre_teen", "young_adult"]
    assert voice_bible.staged(HANA)
    assert voice_bible.stage_of(HANA, "C_HANA_CHILD_DREAM") == "pre_teen"
    assert voice_bible.stage_of(HANA, "C_HANA_PRESENT") == "young_adult"
    assert voice_bible.stage_of(HANA, "C_HANA_CHILD") is None  # not in the glossary (VS-4)
    assert voice_bible.stage_variants(HANA, "pre_teen") == ["C_HANA_CHILD_DREAM"]
    # VS-3: one known age is not staged; a duplicate age counts once.
    assert not voice_bible.staged(GLOSSARY[1]) and voice_bible.stages(GLOSSARY[1]) == ["teenager"]
    twice = {"variants": [{"id": "A", "ageCategory": "pre_teen"}, {"id": "B", "ageCategory": "pre_teen"}]}
    assert voice_bible.stages(twice) == ["pre_teen"] and not voice_bible.staged(twice)
    assert voice_bible.stage_of({"variants": [{"id": "X", "ageCategory": "toddler"}]}, "X") is None


def test_a_stage_key_carries_its_age_and_shares_the_base_key():
    assert voice_bible.character_key("하나", None) == "name:하나"
    assert voice_bible.character_key("하나", None, "pre_teen") == "name:하나#age:pre_teen"
    assert voice_bible.character_key("하나", MASTERS[0], "young_adult") == "master:M1#age:young_adult"
    assert voice_bible.base_key("name:하나#age:pre_teen") == "name:하나" == voice_bible.base_key("name:하나")
    assert voice_bible.is_stage_key("master:M1#age:elderly") and not voice_bible.is_stage_key("name:하나")


def test_a_stage_is_found_only_by_its_own_key_and_never_by_the_fallbacks():
    base = legacy_base()
    child = {**profile("name:하나#age:pre_teen", "voice-child"), "stage": "pre_teen", "variantIds": ["C_HANA_CHILD_DREAM"],
             "names": ["하나"]}
    profiles = [base, child]
    # The base profile saw every id, yet it never answers for a stage key.
    assert voice_bible.find_profile([base], "name:하나#age:young_adult", "C_HANA_PRESENT", "하나") is None
    assert voice_bible.find_profile(profiles, "name:하나#age:pre_teen", "C_HANA_CHILD_DREAM", "하나") is child
    # And a stage profile is never the variant-id or name fallback of a base lookup.
    assert voice_bible.find_profile(profiles, "name:하나", "C_HANA_CHILD", "하나") is base
    assert voice_bible.find_profile([child], "name:다른이름", "C_HANA_CHILD_DREAM", "하나") is None


def test_a_new_stage_profile_records_its_stage_and_only_its_variants():
    new = voice_bible.new_profile(
        key="name:하나#age:pre_teen", name="하나", master=None, entity=HANA, speaker="C_HANA_CHILD_DREAM",
        voice_id="v-1", source="pool", model="eleven_v3", project_id="p1", at=AT, stage="pre_teen",
        variants=voice_bible.stage_variants(HANA, "pre_teen"),
    )
    assert new["stage"] == "pre_teen" and new["baseKey"] == "name:하나"
    assert new["variantIds"] == ["C_HANA_CHILD_DREAM"]
    assert new["traits"] == {"genderPresentation": "female", "vocalAge": "pre-teen"}
    # Without a stage the profile is exactly the pre-VS shape.
    old = voice_bible.new_profile(
        key="name:하나", name="하나", master=None, entity=HANA, speaker="C_HANA_CHILD_DREAM",
        voice_id="v-1", source="pool", model="eleven_v3", project_id="p1", at=AT,
    )
    assert "stage" not in old and "baseKey" not in old
    assert old["variantIds"] == ["C_HANA_CHILD_DREAM", "C_HANA_PRESENT"]


def test_two_ages_of_one_character_may_share_a_voice_but_two_characters_may_not():
    child = {**profile("name:하나#age:pre_teen", "v-same"), "stage": "pre_teen"}
    adult = {**profile("name:하나#age:young_adult", "v-same", status="approved"), "stage": "young_adult"}
    assert voice_bible.conflict(child, [adult]) is None
    assert voice_bible.approve(child, [adult], by="PD", at=AT)["status"] == "approved"
    other = profile("name:민", "v-same", status="approved", role="supporting")
    assert voice_bible.conflict(child, [other]) is other  # a main character still may not share


# --- handler -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seeding_a_two_age_character_makes_one_draft_per_age(monkeypatch):
    stages_on(monkeypatch)
    store = Store([legacy_base()])
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    out = await rc3_voices.seed_all("p1")
    assert "name:하나#age:pre_teen" in out["created"] and "name:하나#age:young_adult" in out["created"]
    child, adult = store.by_key("name:하나#age:pre_teen"), store.by_key("name:하나#age:young_adult")
    assert child["stage"] == "pre_teen" and adult["stage"] == "young_adult"
    assert child["variantIds"] == ["C_HANA_CHILD_DREAM"] and adult["variantIds"] == ["C_HANA_PRESENT"]
    assert child["voice"]["providerVoiceId"] != adult["voice"]["providerVoiceId"]
    assert child["status"] == adult["status"] == "draft"
    assert store.by_key("name:하나")["voice"]["providerVoiceId"] == "voice-old"  # the base is kept as it was
    # 도윤 has one known age and 민 none: their keys do not change (VS-3).
    assert "name:도윤" in out["created"] and "name:민" in out["created"]
    assert not any(k.startswith("name:도윤#") for k in out["created"])
    # Idempotent: a second seed creates nothing.
    again = await rc3_voices.seed_all("p1")
    assert again["created"] == [] and again["existing"] == 4


@pytest.mark.asyncio
async def test_each_variant_speaks_with_its_age_and_an_unknown_one_with_the_base(monkeypatch):
    stages_on(monkeypatch)
    store = Store([legacy_base()])
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    child = await rc3_voices.resolve("p1", "C_HANA_CHILD_DREAM")
    adult = await rc3_voices.resolve("p1", "C_HANA_PRESENT")
    unknown = await rc3_voices.resolve("p1", "C_HANA_CHILD")
    assert child.profile["key"] == "name:하나#age:pre_teen"
    assert adult.profile["key"] == "name:하나#age:young_adult"
    assert unknown.profile["key"] == "name:하나" and unknown.voice_id == "voice-old"
    assert child.voice_id != adult.voice_id


@pytest.mark.asyncio
async def test_a_glossary_variant_without_an_age_speaks_with_the_base_profile(monkeypatch):
    stages_on(monkeypatch)
    no_age = {**HANA, "variants": [*HANA["variants"], {"id": "C_HANA_SCHOOL", "gender": "female"}]}
    store = Store()
    wire(monkeypatch, store, glossary=[no_age], masters=[])
    out = await rc3_voices.seed_all("p1")
    assert sorted(out["created"]) == ["name:하나", "name:하나#age:pre_teen", "name:하나#age:young_adult"]
    base = store.by_key("name:하나")
    assert "stage" not in base and base["variantIds"] == ["C_HANA_SCHOOL"]  # VS-4: only the unknown age
    school = await rc3_voices.resolve("p1", "C_HANA_SCHOOL")
    assert school.profile["key"] == "name:하나"
    assert (await rc3_voices.resolve("p1", "C_HANA_PRESENT")).profile["key"] == "name:하나#age:young_adult"


@pytest.mark.asyncio
async def test_the_cast_or_master_voice_seeds_only_the_oldest_age(monkeypatch):
    stages_on(monkeypatch)
    store = Store(cast={"하나": "voice-cast-hana"})
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    await rc3_voices.seed_all("p1")
    assert store.by_key("name:하나#age:young_adult")["voice"]["providerVoiceId"] == "voice-cast-hana"
    assert store.by_key("name:하나#age:young_adult")["source"] == voice_bible.SOURCE_CAST
    assert store.by_key("name:하나#age:pre_teen")["source"] == voice_bible.SOURCE_POOL
    assert store.by_key("name:하나#age:pre_teen")["voice"]["providerVoiceId"] != "voice-cast-hana"

    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=MASTERS)
    await rc3_voices.seed_all("p1")
    assert store.by_key("master:M1#age:young_adult")["voice"]["providerVoiceId"] == "voice-master-hana"
    assert store.by_key("master:M1#age:pre_teen")["source"] == voice_bible.SOURCE_POOL


@pytest.mark.asyncio
async def test_the_voice_gate_looks_up_and_acknowledges_each_age_on_its_own(monkeypatch):
    stages_on(monkeypatch)
    store = Store([legacy_base()])
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    await rc3_voices.seed_all("p1")
    found = await rc3_voices.lookup("p1", ["C_HANA_CHILD_DREAM", "C_HANA_PRESENT"])
    assert found["C_HANA_CHILD_DREAM"]["characterKey"] == "name:하나#age:pre_teen"
    assert found["C_HANA_PRESENT"]["characterKey"] == "name:하나#age:young_adult"
    ack = {"name:하나#age:young_adult": {"version": 1}}
    blocked = rc3_voice_identity.gate(found, ack)
    assert [b["speaker"] for b in blocked] == ["C_HANA_CHILD_DREAM"]


@pytest.mark.asyncio
async def test_switch_off_is_one_profile_per_character_as_before(monkeypatch):
    stages_on(monkeypatch, False)
    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    out = await rc3_voices.seed_all("p1")
    assert sorted(out["created"]) == ["name:도윤", "name:민", "name:하나"]
    hana = store.by_key("name:하나")
    assert "stage" not in hana and "baseKey" not in hana
    assert hana["variantIds"] == ["C_HANA_CHILD_DREAM", "C_HANA_PRESENT"]
    child = await rc3_voices.resolve("p1", "C_HANA_CHILD_DREAM")
    adult = await rc3_voices.resolve("p1", "C_HANA_PRESENT")
    assert child.profile["key"] == adult.profile["key"] == "name:하나"
    found = await rc3_voices.lookup("p1", ["C_HANA_PRESENT"])
    assert found["C_HANA_PRESENT"]["characterKey"] == "name:하나"

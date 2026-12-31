"""Owner, 2026-12-31: every voice comes from the Korean list, chosen by gender and age; the old premades are retired.
Synthetic people only, Korean and English."""

import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.core import rc3_voices as voice_list
from app.core import rc4_record_voice, voice_bible
from app.core import voice_assignment as va
from app.workers.handlers import rc3_lipsync, rc3_voices
from tests.test_rc3_voice_bible import AT, Store, profile, wire

CHECK_USED = rc3_lipsync.maybe_check_used_voice  # conftest holds the module's own off during a test
BY_ID = {v["id"]: v for v in voice_list.load_voices()}
DREW, RACHEL = "29vD33N1CtxCmqQRPOHJ", "21m00Tcm4TlvDq8ikWAM"


def person(name, *variants, role="main"):
    return {"type": "CHARACTER", "name": name, "role": role,
            "variants": [{"id": i, "gender": g, **({"ageCategory": a} if a else {})} for i, g, a in variants]}


GLOSSARY = [
    person("도윤", ("C_DOYUN_CHILD", "male", "pre_teen"), ("C_DOYUN_NOW", "male", "middle_aged")),
    person("Grandma Rose", ("C_ROSE", "female", "elderly")),
    person("민서", ("C_MINSEO", "female", "young_adult")),
    person("Guard", ("C_GUARD", "male", None), role="supporting"),
]


def kind(voice_id):
    return BY_ID[voice_id]["gender"], BY_ID[voice_id]["group"]


def spoken(store, key):
    return store.by_key(key)["voice"]["providerVoiceId"]


@pytest.mark.asyncio
async def test_every_new_draft_has_a_listed_voice_of_its_gender_and_age(monkeypatch):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", True)
    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    await rc3_voices.seed_all("p1")
    assert kind(spoken(store, "name:도윤#age:pre_teen")) == ("male", "young")
    assert kind(spoken(store, "name:도윤#age:middle_aged")) == ("male", "middle")
    assert kind(spoken(store, "name:Grandma Rose")) == ("female", "older")
    assert kind(spoken(store, "name:민서")) == ("female", "young")
    assert kind(spoken(store, "name:Guard"))[0] == "male" and kind(spoken(store, "name:Guard"))[1] != "older"
    voices = [p["voice"]["providerVoiceId"] for p in store.profiles.values()]
    assert len(set(voices)) == len(voices) and voice_list.NARRATOR_VOICE_ID not in voices


@pytest.mark.asyncio
async def test_one_voice_for_all_ages_is_the_present_days(monkeypatch):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", False)
    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    await rc3_voices.seed_all("p1")  # the child is the glossary's first variant
    assert kind(spoken(store, "name:도윤")) == ("male", "middle")


@pytest.mark.asyncio
async def test_the_approved_step3_age_wins_over_the_glossary(monkeypatch):
    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    with rc4_record_voice.use({"C_MINSEO": {"gender": "female", "ageCategory": "elderly"}}):
        choice = await rc3_voices.resolve("p1", "C_MINSEO")
        assert await _starting(monkeypatch, "C_MINSEO") == ("female", "older")
    assert kind(choice.voice_id) == ("female", "older")


@pytest.mark.asyncio
async def test_an_old_voice_never_seeds_a_draft_but_any_other_known_voice_does(monkeypatch):
    masters = [{"id": "M1", "name": "Grandma Rose", "aliases": [], "voiceId": RACHEL},
               {"id": "M2", "name": "Guard", "aliases": [], "voiceId": "a-designed-voice"}]
    store = Store(cast={"민서": RACHEL})
    wire(monkeypatch, store, glossary=GLOSSARY, masters=masters)
    await rc3_voices.seed_all("p1")
    assert kind(spoken(store, "master:M1")) == ("female", "older") and store.by_key("master:M1")["source"] == "pool"
    assert kind(spoken(store, "name:민서")) == ("female", "young")
    assert spoken(store, "master:M2") == "a-designed-voice"


@pytest.mark.asyncio
async def test_a_stored_profile_with_an_old_voice_is_kept_not_swapped(monkeypatch):
    store = Store([profile("name:민서", RACHEL, status="approved")])
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    choice = await rc3_voices.resolve("p1", "C_MINSEO")
    await rc3_voices.seed_all("p1")
    assert choice.voice_id == RACHEL == spoken(store, "name:민서")
    assert store.by_key("name:민서")["status"] == "approved"


def test_an_old_voice_cannot_be_approved_and_a_new_one_can():
    old = profile("name:민", DREW)
    assert voice_bible.uses_retired_voice(old)
    with pytest.raises(voice_bible.Refused) as refused:
        voice_bible.approve(old, [], by="PD", at=AT)
    assert refused.value.code == "retired_voice"
    new_id = voice_list.character_voices("male")[0]["id"]
    new = voice_bible.with_voice(old, new_id, origin="premade", model="eleven_v3", by="PD", at=AT, reason="picked")
    assert voice_bible.approve(new, [], by="PD", at=AT)["status"] == "approved"
    # One language's own voice counts too.
    other = {**new, "languageVoices": {"en": {"voiceId": DREW}}}
    with pytest.raises(voice_bible.Refused):
        voice_bible.approve(other, [], by="PD", at=AT)


async def _starting(monkeypatch, speaker):
    async def context(project_id):
        return va.glossary_genders(GLOSSARY), {}, {}

    monkeypatch.setattr(rc3_lipsync, "read_voice_context", context)
    return kind(await rc3_lipsync.listed_voice("p1", speaker))


@pytest.mark.asyncio
async def test_the_starting_voice_and_the_series_cast_follow_the_age(monkeypatch):
    store = Store()
    wire(monkeypatch, store, glossary=GLOSSARY, masters=[])
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", rc3_voices.get_id_converter_service)
    assert await _starting(monkeypatch, "C_DOYUN_CHILD") == ("male", "young")
    assert await _starting(monkeypatch, "C_DOYUN_NOW") == ("male", "middle")
    assert await _starting(monkeypatch, "C_ROSE") == ("female", "older")

    async def claim(project_id, identity, voice_id, gender):
        return voice_id

    store.claim_cast_voice = claim
    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: store)
    # The cast holds one voice per character, whichever age speaks first.
    assert kind(await rc3_lipsync.cast_voice("p1", "C_DOYUN_CHILD", "male", "hashed")) == ("male", "middle")


@pytest.mark.asyncio
async def test_a_failed_glossary_read_still_gives_a_voice(monkeypatch):
    class Down:
        async def get_data(self, project_id):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", Down)
    assert (await _starting(monkeypatch, "C_ROSE"))[0] == "female"


# --- the check of the voices in use ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_each_voice_in_use_is_checked_once_a_day_and_a_dead_one_is_logged(monkeypatch, caplog):
    asked = []

    async def check(api_key, voices, client=None):
        asked.append(voices[0][0])
        return ["C_A's voice (gone): missing on the account"] if voices[0][0] == "gone" else []

    monkeypatch.setattr(voice_list, "check_voices", check)
    monkeypatch.setattr(rc3_lipsync, "_used_voice_checks", {})
    monkeypatch.setattr(rc3_lipsync, "_voice_check_tasks", set())
    settings = rc3_lipsync.get_settings()
    day1, day2 = datetime(2026, 12, 31, 23, tzinfo=UTC), datetime(2027, 1, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "", raising=False)
    assert CHECK_USED("gone", "C_A", day1) is False
    monkeypatch.setattr(settings, "elevenlabs_api_key", "key", raising=False)
    assert [CHECK_USED(v, "C_A", d) for v, d in (("gone", day1), ("gone", day1), ("fine", day1), ("gone", day2), (None, day2))] \
        == [True, False, True, True, False]
    await asyncio.gather(*rc3_lipsync._voice_check_tasks)
    assert asked == ["gone", "fine", "gone"]
    assert caplog.text.count("unhealthy voice in use") == 2


@pytest.mark.asyncio
async def test_choose_voice_has_the_voice_that_speaks_checked(monkeypatch):
    checked = []
    monkeypatch.setattr(rc3_lipsync, "maybe_check_used_voice", lambda voice, speaker: checked.append((voice, speaker)))
    for name in ("rc3_voice_bible_enabled", "rc3_series_voices_enabled"):
        monkeypatch.setattr(rc3_lipsync.get_settings(), name, False)
    assert await rc3_lipsync.choose_voice("p1", "C_A", "male", "v-1") == ("v-1", None)
    assert checked == [("v-1", "C_A")]


@pytest.mark.asyncio
async def test_a_redirected_or_ending_voice_is_a_problem():
    def answer(request):
        asked = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"voice_id": "other" if asked == DREW else asked,
                                         "disable_at_unix": 1798675200 if asked == "ending" else None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        problems = await voice_list.check_voices("key", [(DREW, "Drew"), ("ending", "E"), ("fine", "F")], client)
    assert [p.split(":")[0] for p in problems] == ["Drew", "E"]

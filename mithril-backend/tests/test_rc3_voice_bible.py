"""Audio V1 (intent rc3-voices-have-no-identity): the Series Voice Bible."""

import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_voice_bible as route
from app.core import voice_bible
from app.services import credits as credits_module
from app.services.voice_design import Design, Preview
from app.workers.handlers import rc3_lipsync, rc3_voices

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

AT = "2026-11-14T00:00:00+00:00"
USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)

GLOSSARY = [
    {
        "type": "CHARACTER",
        "name": "수완",
        "role": "main",
        "variants": [
            {"id": "C_SUWAN_YOUNG", "gender": "male", "ageCategory": "teenager"},
            {"id": "C_SUWAN_PRESENT", "gender": "male"},
        ],
    },
    {"type": "CHARACTER", "name": "나린", "role": "main", "variants": [{"id": "C_NARIN", "gender": "female"}]},
    {"type": "CHARACTER", "name": "은호", "role": "supporting", "variants": [{"id": "C_EUNHO", "gender": "male"}]},
    {"type": "LOCATION", "name": "마당", "variants": [{"id": "L_YARD"}]},
]
MASTERS = [
    {"id": "C001", "name": "이수완", "aliases": ["수완"], "voiceId": "voice-master-suwan"},
    {"id": "C002", "name": "백은호", "aliases": []},
]


def profile(key, voice="v1", *, status="draft", role="main", version=1, **extra):
    return {
        "characterKey": key,
        "docId": voice_bible.doc_id(key),
        "displayName": key.split(":", 1)[1],
        "names": [key.split(":", 1)[1]],
        "variantIds": [],
        "role": role,
        "status": status,
        "version": version,
        "voice": {"provider": "elevenlabs", "providerVoiceId": voice, "origin": "premade", "model": "eleven_v3"},
        "history": [],
        "references": [],
        **extra,
    }


class Store:
    """The run service's Voice Bible methods, in memory."""

    def __init__(self, profiles=None, cast=None, series="S1", raises=False):
        self.profiles = {p["docId"]: dict(p) for p in profiles or []}
        self.cast = dict(cast or {})
        self.series = series
        self.raises = raises
        self.notes = []

    async def get_project(self, project_id):
        return {"seriesId": self.series} if self.series else {}

    async def voice_bible_scope(self, project_id):
        return None, self.series

    async def list_voice_profiles(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return [dict(p) for p in self.profiles.values()]

    async def list_cast_voices(self, project_id):
        return dict(self.cast)

    async def create_voice_profile(self, project_id, new):
        doc_id = voice_bible.doc_id(new["characterKey"])
        if doc_id in self.profiles:
            return dict(self.profiles[doc_id])
        self.profiles[doc_id] = {**new, "docId": doc_id}
        return {**new, "docId": doc_id}

    async def note_voice_profile_use(self, project_id, doc_id, union):
        self.notes.append((doc_id, union))
        for key, values in union.items():
            self.profiles[doc_id][key] = [*(self.profiles[doc_id].get(key) or []), *values]

    async def change_voice_profile(self, project_id, doc_id, change):
        if doc_id not in self.profiles:
            raise voice_bible.Refused("not_found", "No such voice profile")
        self.profiles[doc_id] = {**change(dict(self.profiles[doc_id])), "docId": doc_id}
        return self.profiles[doc_id]

    def by_key(self, key):
        return self.profiles[voice_bible.doc_id(key)]


class Converter:
    def __init__(self, glossary=GLOSSARY):
        self.glossary = glossary

    async def get_data(self, project_id):
        return {"glossary": self.glossary}


def wire(monkeypatch, store, glossary=GLOSSARY, masters=MASTERS):
    async def load_masters(series_id):
        return masters if series_id else []

    monkeypatch.setattr(rc3_voices, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(rc3_voices, "get_id_converter_service", lambda: Converter(glossary))
    monkeypatch.setattr(rc3_voices, "load_masters", load_masters)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: store)


# --- pure --------------------------------------------------------------------------------------


def test_keys_prefer_a_unique_series_master_and_fall_back_to_the_glossary_name():
    assert voice_bible.doc_id("master:C001") == hashlib.sha1(b"master:C001").hexdigest()
    assert voice_bible.match_master("수완", MASTERS)["id"] == "C001"  # alias, exact
    assert voice_bible.match_master("은호", MASTERS)["id"] == "C002"  # contained, unique
    assert voice_bible.match_master("나린", MASTERS) is None
    two = [*MASTERS, {"id": "C003", "name": "은호 아버지", "aliases": []}]
    assert voice_bible.match_master("은호", two) is None  # ambiguous join is refused (#834)
    assert voice_bible.character_key("수완", MASTERS[0]) == "master:C001"
    assert voice_bible.character_key("나린", None) == "name:나린"


def test_a_profile_is_found_by_key_then_variant_then_name():
    a = {**profile("name:나린"), "variantIds": ["C_NARIN"], "names": ["나린"]}
    b = profile("master:C001")
    assert voice_bible.find_profile([a, b], "master:C001", None, None) is b
    assert voice_bible.find_profile([a, b], "name:한나린", "C_NARIN", "한나린") is a  # renamed
    assert voice_bible.find_profile([a, b], "name:x", "C_OTHER", " 나 린 ") is a  # same name, other spacing
    assert voice_bible.find_profile([a, b], "name:x", "C_OTHER", "x") is None


def test_a_new_profile_is_a_draft_with_what_the_glossary_says():
    new = voice_bible.new_profile(
        key="master:C001", name="수완", master=MASTERS[0], entity=GLOSSARY[0], speaker="C_SUWAN_YOUNG",
        voice_id="v-1", source="pool", model="eleven_v3", project_id="p1", at=AT,
    )
    assert new["status"] == "draft" and new["version"] == 1 and new["approvedBy"] is None
    assert new["traits"] == {"genderPresentation": "male", "vocalAge": "teenage"}
    assert new["variantIds"] == ["C_SUWAN_YOUNG", "C_SUWAN_PRESENT"] and new["names"] == ["수완"]
    assert new["masterId"] == "C001" and new["role"] == "main" and new["projectIds"] == ["p1"]
    assert new["history"][0]["version"] == 1 and new["history"][0]["change"] == "seeded from pool"


def test_a_new_voice_is_a_new_draft_version_and_the_same_voice_is_refused():
    approved = profile("master:C001", "v-old", status="approved", approvedBy="PD", designPreviews=[{"x": 1}])
    changed = voice_bible.with_voice(approved, "v-new", origin="premade", model="eleven_v3", by="PD", at=AT, reason="r")
    assert changed["version"] == 2 and changed["status"] == "draft" and changed["approvedBy"] is None
    assert changed["voice"]["providerVoiceId"] == "v-new" and "designPreviews" not in changed
    assert changed["history"][-1] == {"version": 2, "voiceId": "v-new", "model": "eleven_v3", "origin": "premade",
                                      "change": "r", "by": "PD", "at": AT}
    for voice, code in (("v-old", "same_voice"), ("  ", "no_voice")):
        with pytest.raises(voice_bible.Refused) as refused:
            voice_bible.with_voice(approved, voice, origin="premade", model="eleven_v3", by=None, at=AT, reason="r")
        assert refused.value.code == code
    # A model change on the same voice id is a new version too: identity is (voice, model).
    assert voice_bible.with_voice(approved, "v-old", origin="premade", model="eleven_v4", by=None, at=AT,
                                  reason="model")["version"] == 2


def test_approval_refuses_a_main_character_sharing_an_approved_voice():
    narin = profile("name:나린", "v-shared")
    other_main = profile("master:C001", "v-shared", status="approved")
    extra = profile("name:행인", "v-shared", status="approved", role="extra")
    with pytest.raises(voice_bible.Refused) as refused:
        voice_bible.approve(narin, [other_main], by="PD", at=AT)
    assert refused.value.code == "shared_voice"
    with pytest.raises(voice_bible.Refused):
        voice_bible.approve(narin, [extra], by="PD", at=AT)  # one of the two is a main character
    passer = profile("name:행인2", "v-shared", role="extra", references=[{"url": "u"}])
    done = voice_bible.approve(passer, [extra], by="PD", at=AT)  # two extras may share
    assert done["status"] == "approved" and done["approvedVersion"] == 1
    assert done["references"] == [{"url": "u", "approvedBy": "PD", "approvedAt": AT}]
    with pytest.raises(voice_bible.Refused) as again:
        voice_bible.approve(done, [], by="PD", at=AT)
    assert again.value.code == "already_approved"


def test_a_child_is_never_approved_with_a_ready_made_adult_voice():
    """Owner review 2026-12-20: little 백은호 (pre-teen) was approved with the pool's adult male voice and spoke as a man."""
    boy = profile("name:백은호#age:pre_teen", "v-pool", stage="pre_teen")
    with pytest.raises(voice_bible.Refused) as refused:
        voice_bible.approve(boy, [], by="PD", at=AT, child_voice=True)
    assert refused.value.code == "child_needs_designed_voice"
    assert voice_bible.approve(boy, [], by="PD", at=AT)["status"] == "approved"  # switch off: as before
    designed = {**boy, "voice": {**boy["voice"], "origin": "designed"}}
    assert voice_bible.approve(designed, [], by="PD", at=AT, child_voice=True)["status"] == "approved"
    for stage in ("young_child", "pre_teen"):
        assert voice_bible.needs_designed_voice({**boy, "stage": stage})
    for stage in ("teenager", "young_adult", "elderly"):  # a teenager keeps the VS-9 mark only
        assert not voice_bible.needs_designed_voice({**boy, "stage": stage})
        assert voice_bible.approve({**boy, "stage": stage}, [], by="PD", at=AT, child_voice=True)["status"] == "approved"
    # No life stage: the age its traits say, in either language's story (the traits are written in English).
    for age, child in (("pre-teen", True), ("Young child", True), ("late teens", False), ("", False)):
        unstaged = profile("name:아이", "v-pool", traits={"vocalAge": age})
        assert voice_bible.needs_designed_voice(unstaged) is child
    assert voice_bible.needs_designed_voice({**boy, "stage": "adult", "traits": {"vocalAge": "pre-teen"}}) is False


def test_a_childs_built_design_description_asks_for_a_youthful_adult_actor_never_an_age():
    """The provider refuses a description naming a child's age (403 blocked_generation, 2026-12-20)."""
    boy = {**profile("name:백은호#age:pre_teen", stage="pre_teen"), "languages": {"primary": "ko"},
           "traits": {"vocalAge": "pre-teen", "genderPresentation": "male", "pitch": "high"}}
    built = voice_bible.design_description(boy, child_voice=True)
    assert built == ("A light, bright, boyish voice performed by an adult voice actor, as used for the plucky hero of a "
                     "cartoon, high pitch. Speaks Korean natively.")
    assert "pre-teen" not in built and "child" not in built
    girl = {**boy, "traits": {**boy["traits"], "genderPresentation": "female"}}
    assert "girlish" in voice_bible.design_description(girl, child_voice=True)
    nobody = {**boy, "traits": {"vocalAge": "pre-teen"}}
    assert "youthful voice performed by an adult" in voice_bible.design_description(nobody, child_voice=True)
    assert voice_bible.design_description(boy) == "A pre-teen male voice, high pitch. Speaks Korean natively."  # off
    man = {**boy, "stage": "young_adult", "traits": {**boy["traits"], "vocalAge": "young adult"}}
    assert voice_bible.design_description(man, child_voice=True) == "A young adult male voice, high pitch. Speaks Korean natively."
    written = {**boy, "traits": {"description": "A light, bright, boyish voice of an adult cartoon voice actor."}}
    assert voice_bible.design_description(written, child_voice=True) == written["traits"]["description"]


def test_traits_keep_known_keys_and_languages_are_checked():
    p = profile("name:나린")
    out = voice_bible.with_traits(p, {"pitch": " high ", "bogus": "x", "pace": ""},
                                  {"primary": "KO", "secondary": ["en", "en", "ko", "xx"]})
    assert out["traits"] == {"pitch": "high"} and out["version"] == 1
    assert out["languages"] == {"primary": "ko", "secondary": ["en"]}
    for traits, languages, code in (({"pitch": "x" * 301}, None, "trait_too_long"),
                                    ({}, {"primary": "fr"}, "bad_language")):
        with pytest.raises(voice_bible.Refused) as refused:
            voice_bible.with_traits(p, traits, languages)
        assert refused.value.code == code


def test_the_design_description_comes_from_traits_or_the_pd_and_must_fit():
    p = {**profile("name:나린"), "languages": {"primary": "ko"},
         "traits": {"vocalAge": "late teens", "genderPresentation": "female", "pitch": "mid-high", "timbre": "bright",
                    "style": "direct, teasing with friends."}}
    assert voice_bible.design_description(p) == (
        "A late teens female voice, mid-high pitch, bright timbre. direct, teasing with friends. Speaks Korean natively."
    )
    written = {**p, "traits": {"description": "A calm, low, husky voice of a tired detective."}}
    assert voice_bible.design_description(written) == "A calm, low, husky voice of a tired detective."
    with pytest.raises(voice_bible.Refused) as refused:
        voice_bible.design_description({**p, "traits": {"description": "short"}})
    assert refused.value.code == "description_length"
    assert voice_bible.preview_text("x" * 99) is None and voice_bible.preview_text(" " + "x" * 100) == "x" * 100


# --- render time -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_draft_is_seeded_from_the_old_cast_then_the_master_then_the_pool(monkeypatch):
    store = Store(cast={"수완": "voice-cast-suwan"})
    wire(monkeypatch, store)
    suwan = await rc3_voices.resolve("p1", "C_SUWAN_YOUNG")
    assert suwan.voice_id == "voice-cast-suwan"
    assert suwan.profile == {"key": "master:C001", "docId": voice_bible.doc_id("master:C001"), "version": 1,
                             "status": "draft", "model": "eleven_v3", "expressiveness": None,
                             "primaryLanguage": "ko", "languageVoices": {}}
    assert store.by_key("master:C001")["source"] == "rc3VoiceCast"

    store2 = Store()
    wire(monkeypatch, store2)
    assert (await rc3_voices.resolve("p1", "C_SUWAN_PRESENT")).voice_id == "voice-master-suwan"
    eunho = await rc3_voices.resolve("p1", "C_EUNHO")
    narin = await rc3_voices.resolve("p1", "C_NARIN")
    assert store2.by_key("master:C002")["source"] == "pool" and eunho.profile["key"] == "master:C002"
    assert narin.profile["key"] == "name:나린"
    assert len({eunho.voice_id, narin.voice_id, "voice-master-suwan"}) == 3


@pytest.mark.asyncio
async def test_a_renamed_character_keeps_its_voice(monkeypatch):
    store = Store()
    wire(monkeypatch, store)
    first = await rc3_voices.resolve("p1", "C_SUWAN_YOUNG")
    # The next episode's glossary spells the name and the id differently (#984).
    renamed = [{"type": "CHARACTER", "name": "이수완", "role": "main", "variants": [{"id": "C_LEESUWAN", "gender": "male"}]}]
    wire(monkeypatch, store, glossary=renamed)
    again = await rc3_voices.resolve("p2", "C_LEESUWAN")
    assert again.voice_id == first.voice_id and again.profile["key"] == "master:C001"
    assert store.notes[-1][1] == {"variantIds": ["C_LEESUWAN"], "names": ["이수완"], "projectIds": ["p2"]}

    # Without a series: the variant id finds the profile after the glossary renames the character.
    solo = Store(series=None)
    wire(monkeypatch, solo)
    narin = await rc3_voices.resolve("p1", "C_NARIN")
    wire(monkeypatch, solo, glossary=[{"type": "CHARACTER", "name": "한나린", "variants": [{"id": "C_NARIN"}]}])
    assert (await rc3_voices.resolve("p1", "C_NARIN")).voice_id == narin.voice_id
    assert len(solo.profiles) == 1


@pytest.mark.asyncio
async def test_resolve_gives_none_on_any_error(monkeypatch):
    wire(monkeypatch, Store(raises=True))
    assert await rc3_voices.resolve("p1", "C_NARIN") is None


@pytest.mark.asyncio
async def test_seeding_makes_one_draft_per_character_and_is_idempotent(monkeypatch):
    store = Store()
    wire(monkeypatch, store)
    first = await rc3_voices.seed_all("p1")
    assert sorted(first["created"]) == ["master:C001", "master:C002", "name:나린"]
    assert first["characters"] == 3 and first["existing"] == 0
    assert all(p["status"] == "draft" for p in store.profiles.values())
    assert await rc3_voices.seed_all("p1") == {"created": [], "existing": 3, "characters": 3}


@pytest.mark.asyncio
async def test_choose_voice_prefers_the_bible_then_the_cast_then_the_hash(monkeypatch):
    settings = rc3_lipsync.get_settings()
    choice = rc3_voices.Choice("voice-bible", {"key": "name:나린", "version": 2})

    async def resolve(project_id, speaker):
        return choice

    async def cast(project_id, speaker, gender, hashed):
        return "voice-cast"

    monkeypatch.setattr(rc3_voices, "resolve", resolve)
    monkeypatch.setattr(rc3_lipsync, "cast_voice", cast)
    monkeypatch.setattr(settings, "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(settings, "rc3_series_voices_enabled", True)
    assert await rc3_lipsync.choose_voice("p1", "C_NARIN", "female", "hashed") == ("voice-bible", choice.profile)
    choice = None
    assert await rc3_lipsync.choose_voice("p1", "C_NARIN", "female", "hashed") == ("voice-cast", None)
    monkeypatch.setattr(settings, "rc3_series_voices_enabled", False)
    monkeypatch.setattr(settings, "rc3_voice_bible_enabled", False)
    assert await rc3_lipsync.choose_voice("p1", "C_NARIN", "female", "hashed") == ("hashed", None)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_keeps_the_profile_that_spoke(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run!", "speaker": "C_NARIN", "beats": []})
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "fits_duration", lambda *a: True)

    async def gender(project_id, speaker):
        return "female"

    async def choose(project_id, speaker, g, hashed):
        return "voice-bible", {"key": "name:나린", "version": 2}

    async def v3_line(*a, **_):
        return SimpleNamespace(words=[{"end": 1.0}])

    async def reference_url(*a, **_):
        return "https://ref"

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "reference_url", reference_url)
    prepared = await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]}, direction_doc={}, script={},
        duration_sec=5, tmpdir="/tmp", media=None,
    )
    assert prepared.voice_id == "voice-bible" and prepared.voice_profile == {"key": "name:나린", "version": 2}


# --- routes ------------------------------------------------------------------------------------


def flags(monkeypatch, bible=True, design=False, child=False):
    monkeypatch.setattr(route, "get_settings", lambda: SimpleNamespace(
        rc3_voice_bible_enabled=bible, rc3_voice_design_enabled=design, elevenlabs_api_key="k",
        rc3_voice_design_model="eleven_ttv_v3", rc3_voice_design_usd_per_call=0.25, rc4_child_voice_enabled=child,
    ))


@pytest.mark.asyncio
async def test_every_route_is_refused_without_its_gate(monkeypatch):
    flags(monkeypatch, bible=False)
    with pytest.raises(HTTPException) as off:
        await route.seed_profiles(route.ProjectRequest(project_id="p1"), USER)
    assert off.value.status_code == 403 and off.value.detail["code"] == "voice_bible_disabled"
    flags(monkeypatch, bible=True, design=False)
    with pytest.raises(HTTPException) as paid:
        await route.design_voice(route.DesignRequest(project_id="p1", doc_id="d"), USER)
    assert paid.value.detail["code"] == "voice_design_disabled"


@pytest.mark.asyncio
async def test_the_pd_sets_a_voice_and_approval_checks_shared_voices(monkeypatch):
    narin = profile("name:나린", "v-narin")
    suwan = profile("master:C001", "v-suwan", status="approved")
    store = Store([narin, suwan])
    wire(monkeypatch, store)
    flags(monkeypatch)
    out = await route.set_voice(route.VoiceRequest(project_id="p1", doc_id=narin["docId"], voice_id="v-suwan"), USER)
    assert out["version"] == 2 and out["status"] == "draft"
    assert store.by_key("name:나린")["history"][-1]["by"] == "PD Kim"
    with pytest.raises(HTTPException) as shared:
        await route.approve_profile(route.ProfileRequest(project_id="p1", doc_id=narin["docId"]), USER)
    assert shared.value.status_code == 409 and shared.value.detail["code"] == "shared_voice"
    await route.set_voice(route.VoiceRequest(project_id="p1", doc_id=narin["docId"], voice_id="v-own"), USER)
    done = await route.approve_profile(route.ProfileRequest(project_id="p1", doc_id=narin["docId"]), USER)
    assert done["status"] == "approved" and store.by_key("name:나린")["approvedVersion"] == 3
    with pytest.raises(HTTPException) as missing:
        await route.approve_profile(route.ProfileRequest(project_id="p1", doc_id="nope"), USER)
    assert missing.value.status_code == 404


@pytest.mark.asyncio
async def test_a_child_on_a_ready_made_voice_is_asked_for_a_designed_one_before_approval(monkeypatch):
    boy = {**profile("name:백은호#age:pre_teen", "v-pool", stage="pre_teen"), "languages": {"primary": "ko"},
           "traits": {"vocalAge": "pre-teen", "genderPresentation": "male"}}
    store = Store([boy])
    wire(monkeypatch, store)
    flags(monkeypatch, design=True, child=True)
    with pytest.raises(HTTPException) as refused:
        await route.approve_profile(route.ProfileRequest(project_id="p1", doc_id=boy["docId"]), USER)
    assert refused.value.status_code == 409 and refused.value.detail["code"] == "child_needs_designed_voice"
    asked = []

    async def design_previews(description, api_key, *, model, text=None):
        asked.append(description)
        return Design([Preview(f"g{i}", b"mp3", "audio/mpeg", 4.0, "ko") for i in range(2)], "안녕")

    async def create_voice(name, description, generated_voice_id, api_key, *, labels=None, not_selected=None):
        asked.append(description)
        return "v-child"

    async def upload(data, key, content_type):
        return f"https://cdn/{key}"

    class Credits:
        async def record_credit(self, **kwargs):
            pass

    monkeypatch.setattr(route.voice_design, "design_previews", design_previews)
    monkeypatch.setattr(route.voice_design, "create_voice", create_voice)
    monkeypatch.setattr(route, "upload_video", upload)
    monkeypatch.setattr(credits_module, "get_credits_service", lambda: Credits())
    await route.design_voice(route.DesignRequest(project_id="p1", doc_id=boy["docId"]), USER)
    await route.pick_design(route.PickRequest(project_id="p1", doc_id=boy["docId"], generated_voice_id="g0"), USER)
    assert all("boyish voice performed by an adult voice actor" in d for d in asked)
    done = await route.approve_profile(route.ProfileRequest(project_id="p1", doc_id=boy["docId"]), USER)
    assert done["status"] == "approved" and store.by_key(boy["characterKey"])["voice"]["providerVoiceId"] == "v-child"


@pytest.mark.asyncio
async def test_a_refused_description_and_a_full_voice_account_are_said_plainly(monkeypatch):
    narin = {**profile("name:나린", "v-pool"), "languages": {"primary": "ko"},
             "traits": {"description": "A young Korean boy around nine years old, clear and bright."}}
    store = Store([narin])
    wire(monkeypatch, store)
    flags(monkeypatch, design=True)
    booked = []

    class Credits:
        async def record_credit(self, **kwargs):
            booked.append(kwargs)

    monkeypatch.setattr(credits_module, "get_credits_service", lambda: Credits())

    async def blocked(*a, **k):
        raise RuntimeError('ElevenLabs Voice Design error 403: {"detail":{"status":"blocked_generation"}}')

    monkeypatch.setattr(route.voice_design, "design_previews", blocked)
    with pytest.raises(HTTPException) as refused:
        await route.design_voice(route.DesignRequest(project_id="p1", doc_id=narin["docId"]), USER)
    assert (refused.value.status_code, refused.value.detail["code"]) == (422, "design_blocked") and not booked

    async def other(*a, **k):
        raise RuntimeError("ElevenLabs Voice Design error 500: boom")

    monkeypatch.setattr(route.voice_design, "design_previews", other)
    with pytest.raises(HTTPException) as failed:
        await route.design_voice(route.DesignRequest(project_id="p1", doc_id=narin["docId"]), USER)
    assert (failed.value.status_code, failed.value.detail["code"]) == (502, "design_failed")

    store.by_key("name:나린")["designPreviews"] = [{"generatedVoiceId": "g1"}]

    async def full(*a, **k):
        raise RuntimeError('ElevenLabs create voice error 400: {"detail":{"status":"voice_limit_reached"}}')

    monkeypatch.setattr(route.voice_design, "create_voice", full)
    with pytest.raises(HTTPException) as no_room:
        await route.pick_design(route.PickRequest(project_id="p1", doc_id=narin["docId"], generated_voice_id="g1"), USER)
    assert (no_room.value.status_code, no_room.value.detail["code"]) == (409, "voice_limit")

    async def broken(*a, **k):
        raise RuntimeError("ElevenLabs create voice error 500: boom")

    monkeypatch.setattr(route.voice_design, "create_voice", broken)
    with pytest.raises(HTTPException) as other_fail:
        await route.pick_design(route.PickRequest(project_id="p1", doc_id=narin["docId"], generated_voice_id="g1"), USER)
    assert other_fail.value.detail["code"] == "create_failed"


@pytest.mark.asyncio
async def test_a_pipeline_a_pick_reaches_the_masters_profile(monkeypatch):
    store = Store()
    wire(monkeypatch, store)
    flags(monkeypatch)
    out = await route.set_voice(route.VoiceRequest(project_id="p1", master_id="C002", voice_id="v-card"), USER)
    eunho = store.by_key("master:C002")
    assert out["voiceId"] == "v-card" and eunho["status"] == "draft" and eunho["source"] == "characterMaster"
    again = await route.set_voice(route.VoiceRequest(project_id="p1", master_id="C002", voice_id="v-card"), USER)
    assert again["version"] == out["version"]  # the same pick again changes nothing
    store.series = None
    with pytest.raises(HTTPException) as solo:
        await route.set_voice(route.VoiceRequest(project_id="p1", master_id="C002", voice_id="v"), USER)
    assert solo.value.detail["code"] == "no_series"


@pytest.mark.asyncio
async def test_voice_design_keeps_previews_and_a_pick_becomes_a_designed_version(monkeypatch):
    narin = {**profile("name:나린", "v-pool"), "languages": {"primary": "ko"},
             "traits": {"description": "A bright, quick, teasing voice of a Korean high-school girl."}}
    store = Store([narin])
    wire(monkeypatch, store)
    flags(monkeypatch, design=True)
    calls, uploads, booked = [], [], []

    async def design_previews(description, api_key, *, model, text=None):
        calls.append(("design", description, model, text))
        return Design([Preview(f"g{i}", b"mp3", "audio/mpeg", 4.2, "ko") for i in range(3)], "안녕하세요")

    async def create_voice(name, description, generated_voice_id, api_key, *, labels=None, not_selected=None):
        calls.append(("create", name, generated_voice_id, not_selected))
        return "v-designed"

    async def upload(data, key, content_type):
        uploads.append(key)
        return f"https://cdn/{key}"

    class Credits:
        async def record_credit(self, **kwargs):
            booked.append(kwargs)

    monkeypatch.setattr(route.voice_design, "design_previews", design_previews)
    monkeypatch.setattr(route.voice_design, "create_voice", create_voice)
    monkeypatch.setattr(route, "upload_video", upload)
    monkeypatch.setattr(credits_module, "get_credits_service", lambda: Credits())

    out = await route.design_voice(route.DesignRequest(project_id="p1", doc_id=narin["docId"]), USER)
    assert [p["generatedVoiceId"] for p in out["previews"]] == ["g0", "g1", "g2"]
    assert calls[0] == ("design", narin["traits"]["description"], "eleven_ttv_v3", None)
    assert uploads[0] == f"voice-bible/series/S1/{narin['docId']}/design/g0.mp3"
    assert booked[0]["job_type"] == "rc3_voice_design" and booked[0]["estimated"] is True
    assert store.by_key("name:나린")["version"] == 1  # previews alone change nothing

    with pytest.raises(HTTPException) as unknown:
        await route.pick_design(route.PickRequest(project_id="p1", doc_id=narin["docId"], generated_voice_id="g9"), USER)
    assert unknown.value.detail["code"] == "unknown_preview"
    picked = await route.pick_design(
        route.PickRequest(project_id="p1", doc_id=narin["docId"], generated_voice_id="g1"), USER
    )
    stored = store.by_key("name:나린")
    assert picked == {"docId": narin["docId"], "characterKey": "name:나린", "version": 2, "status": "draft",
                      "voiceId": "v-designed"}
    assert calls[-1] == ("create", "Mithril 나린", "g1", ["g0", "g2"])
    assert stored["voice"]["origin"] == "designed" and "designPreviews" not in stored
    assert stored["references"] == [{"assetKey": f"voice-bible/series/S1/{narin['docId']}/design/g1.mp3",
                                     "url": f"https://cdn/voice-bible/series/S1/{narin['docId']}/design/g1.mp3",
                                     "lang": "ko", "delivery": "neutral", "text": "안녕하세요",
                                     "approvedBy": None, "approvedAt": None}]

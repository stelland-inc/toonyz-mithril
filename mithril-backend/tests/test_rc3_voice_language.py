"""Audio V3 (intent rc3-names-and-languages-drift): language per line, the lexicon, per-language voices."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_voice_bible as route
from app.core import pronunciation, speech_language, voice_bible
from app.services import credits as credits_module
from app.services import tts
from app.workers.handlers import rc3_lipsync, rc3_voices
from tests.test_rc3_voice_bible import USER, Store, profile, wire

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

AT = "2026-11-14T00:00:00+00:00"
GLOSSARY = [
    {"type": "CHARACTER", "name": "수완", "variants": [{"id": "C_SUWAN"}]},
    {"type": "LOCATION", "name": "사방신 사당", "variants": [{"id": "L_SHRINE"}]},
    {"type": "ITEM", "name": "Elysion", "variants": [{"id": "I_SWORD"}]},
    {"type": "EVENT", "name": "x", "variants": []},
]


class LexiconStore(Store):
    def __init__(self, *a, lexicon=None, **kw):
        super().__init__(*a, **kw)
        self.lexicon = lexicon

    async def get_lexicon(self, project_id):
        return self.lexicon

    async def change_lexicon(self, project_id, change):
        self.lexicon = change(self.lexicon)
        return self.lexicon


# --- language ----------------------------------------------------------------------------------


def test_romanised_korean_is_flagged_and_english_is_not():
    assert speech_language.romanised_korean("Oppa, saranghae! Daebak. Jeongmal?") == [
        "oppa", "saranghae", "daebak", "jeongmal"
    ]
    assert speech_language.romanised_korean("Banana and pizza for people at the museum.") == []
    assert speech_language.resolve_line("Oppa, wait!") == {
        "primary": "en", "secondary": [], "flags": {"romanisedKorean": ["oppa"]}
    }


def test_a_line_without_letters_takes_the_characters_language_and_only_one_language_goes_to_tts():
    assert speech_language.resolve_line("...!", "ko") == {"primary": "ko", "secondary": []}
    assert speech_language.resolve_line("...!") == {"primary": None, "secondary": []}
    assert speech_language.tts_language_code({"primary": "ko", "secondary": []}) == "ko"
    assert speech_language.tts_language_code({"primary": "ko", "secondary": ["en"]}) is None
    assert speech_language.tts_language_code(None) is None


# --- lexicon -----------------------------------------------------------------------------------


def test_terms_are_checked_and_seeded_from_the_glossary():
    terms = pronunciation.clean_terms([{"term": " 사방신 ", "alias": "사방-신"}, {"term": "Eunho", "ipa": "ɯnho"}])
    assert terms == [
        {"term": "사방신", "lang": "ko", "alias": "사방-신", "ipa": None, "source": "pd"},
        {"term": "Eunho", "lang": "en", "alias": None, "ipa": "ɯnho", "source": "pd"},
    ]
    for bad, code in (([{"term": "a"}, {"term": "A"}], "duplicate_term"), ([{"term": "a", "lang": "fr"}], "bad_language"),
                      ([{"term": ""}], "bad_term")):
        with pytest.raises(pronunciation.Refused) as refused:
            pronunciation.clean_terms(bad)
        assert refused.value.code == code
    seeded, added = pronunciation.seed_terms(GLOSSARY, terms)
    assert added == 3 and [t["term"] for t in seeded[2:]] == ["수완", "사방신 사당", "Elysion"]
    assert seeded[-1]["lang"] == "en" and seeded[-1]["source"] == "glossary" and seeded[-1]["alias"] is None
    assert pronunciation.seed_terms(GLOSSARY, seeded)[1] == 0


def test_rules_prefer_alias_and_match_korean_without_word_boundaries():
    terms = pronunciation.clean_terms([
        {"term": "수완", "alias": "수-완", "ipa": "su.wan"},
        {"term": "사방신 사당", "ipa": "sa.baŋ.ɕin"},
        {"term": "Eunho", "alias": "Eun-ho"},
        {"term": "Elysion"},
    ])
    assert pronunciation.rules(terms) == [
        {"type": "phoneme", "string_to_replace": "사방신 사당", "phoneme": "sa.baŋ.ɕin", "alphabet": "ipa",
         "case_sensitive": True, "word_boundaries": False},
        {"type": "alias", "string_to_replace": "Eunho", "alias": "Eun-ho", "case_sensitive": True,
         "word_boundaries": True},
        {"type": "alias", "string_to_replace": "수완", "alias": "수-완", "case_sensitive": True,
         "word_boundaries": False},
    ]


def test_tts_uses_the_last_synced_dictionary_version_only():
    lexicon = pronunciation.with_terms(None, [], by="PD", at=AT)
    assert lexicon["version"] == 1 and pronunciation.locators(lexicon) == []
    synced = pronunciation.with_sync(lexicon, dictionary_id="pd1", version_id="ver1", synced_version=1,
                                     synced_rules=[{"x": 1}], by="PD", at=AT)
    assert pronunciation.locators(synced) == [{"pronunciation_dictionary_id": "pd1", "version_id": "ver1"}]
    edited = pronunciation.with_terms(synced, [], by="PD", at=AT)
    assert edited["version"] == 2 and pronunciation.locators(edited) == pronunciation.locators(synced)
    empty = pronunciation.with_sync(edited, dictionary_id="pd1", version_id="ver2", synced_version=2,
                                    synced_rules=[], by="PD", at=AT)
    assert pronunciation.locators(empty) == []


# --- the voice path ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tts_sends_language_and_dictionaries_only_when_given(monkeypatch):
    bodies = []

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers, json):
            bodies.append(json)
            return SimpleNamespace(status_code=200, content=b"mp3", text="")

    class NoLimit:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(tts.httpx, "AsyncClient", Client)
    monkeypatch.setattr(tts, "distributed_rate_limit", lambda name: NoLimit())
    locators = [{"pronunciation_dictionary_id": f"d{i}", "version_id": "v"} for i in range(4)]
    await tts.synthesize_dialogue("hi", "v1", "k", language_code="ko", pronunciation_dictionary_locators=locators)
    await tts.synthesize_dialogue("hi", "v1", "k")
    assert bodies[0]["language_code"] == "ko" and len(bodies[0]["pronunciation_dictionary_locators"]) == 3
    assert bodies[1] == {"text": "hi", "model_id": "eleven_multilingual_v2"}


@pytest.mark.asyncio
async def test_the_voice_plan_follows_the_line_language_with_its_gate(monkeypatch):
    settings = rc3_lipsync.get_settings()
    synced = pronunciation.with_sync({"terms": [], "version": 1}, dictionary_id="pd1", version_id="ver1",
                                     synced_version=1, synced_rules=[{"x": 1}], by="PD", at=AT)
    store = LexiconStore(lexicon=synced)
    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: store)
    narin = {"primaryLanguage": "ko", "languageVoices": {"en": "v-narin-en"}}
    monkeypatch.setattr(settings, "rc3_voice_language_enabled", False)
    monkeypatch.setattr(settings, "rc3_audio_fixes_enabled", True)
    assert await rc3_lipsync.voice_plan("p1", "Run!", "v-narin", narin) == (
        "v-narin", {"primary": "en", "secondary": []}, None, None
    )
    monkeypatch.setattr(settings, "rc3_voice_language_enabled", True)
    locator = [{"pronunciation_dictionary_id": "pd1", "version_id": "ver1"}]
    assert await rc3_lipsync.voice_plan("p1", "Run!", "v-narin", narin) == (
        "v-narin-en", {"primary": "en", "secondary": []}, {"language_code": "en", "dictionaries": locator},
        {"dictionaries": locator},
    )
    voice, language, v3, _ = await rc3_lipsync.voice_plan("p1", "이건 정말 위험한 계획이야, okay?", "v-narin", narin)
    assert voice == "v-narin" and language["secondary"] == ["en"] and v3 == {"dictionaries": locator}
    assert (await rc3_lipsync.voice_plan("p1", "...", "v-narin", narin))[1] == {"primary": "ko", "secondary": []}
    store.lexicon = None
    assert (await rc3_lipsync.voice_plan("p1", "수완아!", "v-narin", None))[2:] == ({"language_code": "ko"}, None)


@pytest.mark.asyncio
async def test_v3_and_v2_lines_carry_their_options_into_request_and_cache(monkeypatch):
    calls, keys = [], []

    async def synth(text, voice_id, api_key, model_id=None, **kw):
        calls.append((model_id, kw))
        return b"mp3"

    async def get_cache(project_id, cache_hash):
        keys.append(cache_hash)
        return None

    async def nothing(*a, **k):
        return None

    async def miss(project_id, cache_hash, dest):
        keys.append(cache_hash)
        return False

    async def words(*a, **k):
        return [{"text": "Run", "start": 0.0, "end": 0.4}]

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    for name, fake in (("get_tts_v3_cache", get_cache), ("put_tts_v3_cache", nothing),
                       ("get_tts_v3_transcript", nothing), ("put_tts_v3_transcript", nothing),
                       ("try_download_tts_cache", miss), ("upload_tts_cache", nothing)):
        monkeypatch.setattr(rc3_lipsync.dialogue_mux, name, fake)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", words)
    locator = [{"pronunciation_dictionary_id": "pd1", "version_id": "ver1"}]
    await rc3_lipsync.v3_line("p1", "Run!", "v1", "", "k", options={"language_code": "en", "dictionaries": locator})
    await rc3_lipsync.v3_line("p1", "Run!", "v1", "", "k")
    assert calls[0][1] == {"language_code": "en", "pronunciation_dictionary_locators": locator}
    assert calls[1][1] == {}  # without options the request is exactly as before
    assert keys[0] != keys[1]
    await rc3_lipsync.v2_line("p1", "Run!", "v1", "k", "/tmp/x.mp3", None, {"dictionaries": locator})
    assert calls[-1] == (None, {"pronunciation_dictionary_locators": locator})


# --- the Voice Bible per language --------------------------------------------------------------


def test_a_voice_per_language_is_a_new_draft_version_and_the_main_voice_removes_it():
    approved = profile("name:나린", "v-main", status="approved", version=2)
    out = voice_bible.with_language_voice(approved, "EN", "v-en", by="PD", at=AT, reason="identity drifts in English")
    assert out["languageVoices"] == {"en": {"voiceId": "v-en", "by": "PD", "at": AT}}
    assert out["version"] == 3 and out["status"] == "draft" and out["history"][-1]["lang"] == "en"
    assert voice_bible.language_voice(out, "en") == "v-en" and voice_bible.language_voice(out, "ko") == "v-main"
    back = voice_bible.with_language_voice(out, "en", "v-main", by="PD", at=AT, reason="r")
    assert back["languageVoices"] == {} and back["version"] == 4
    for lang, voice, code in (("en", "v-main", "same_voice"), ("fr", "v-x", "bad_language")):
        with pytest.raises(voice_bible.Refused) as refused:
            voice_bible.with_language_voice(back, lang, voice, by="PD", at=AT, reason="r")
        assert refused.value.code == code
    assert rc3_voices.profile_ref({**out, "languages": {"primary": "ko"}})["languageVoices"] == {"en": "v-en"}


def test_reference_samples_are_one_per_language_and_approved_one_by_one():
    p = profile("name:나린", references=[{"assetKey": "old-ko", "lang": "ko", "delivery": "neutral", "approvedBy": "PD"},
                                        {"assetKey": "en-1", "lang": "en", "delivery": "neutral"}])
    out = voice_bible.with_reference(p, {"assetKey": "new-ko", "lang": "ko", "delivery": "neutral"})
    assert [r["assetKey"] for r in out["references"]] == ["en-1", "new-ko"]
    assert out["references"][-1]["approvedBy"] is None and out["version"] == p["version"]
    done = voice_bible.approve_reference(out, "new-ko", by="PD", at=AT)
    assert done["references"][-1]["approvedBy"] == "PD" and done["references"][0].get("approvedBy") is None
    with pytest.raises(voice_bible.Refused):
        voice_bible.approve_reference(out, "nope", by="PD", at=AT)
    with pytest.raises(voice_bible.Refused):
        voice_bible.reference_text("short")


# --- routes ------------------------------------------------------------------------------------


def flags(monkeypatch, language=True, bible=True):
    monkeypatch.setattr(route, "get_settings", lambda: SimpleNamespace(
        rc3_voice_bible_enabled=bible, rc3_voice_design_enabled=False, rc3_voice_language_enabled=language,
        elevenlabs_api_key="k",
    ))


@pytest.mark.asyncio
async def test_lexicon_routes_seed_save_and_sync(monkeypatch):
    store = LexiconStore()
    wire(monkeypatch, store)

    class Converter:
        async def get_data(self, project_id):
            return {"glossary": GLOSSARY}

    import app.services.firestore as fs

    monkeypatch.setattr(fs, "get_id_converter_service", lambda: Converter())
    flags(monkeypatch, language=False)
    with pytest.raises(HTTPException) as off:
        await route.seed_lexicon(route.ProjectRequest(project_id="p1"), USER)
    assert off.value.status_code == 403 and off.value.detail["code"] == "voice_language_disabled"

    flags(monkeypatch, bible=False)  # the lexicon does not need the Voice Bible
    seeded = await route.seed_lexicon(route.ProjectRequest(project_id="p1"), USER)
    assert seeded["added"] == 3 and seeded["version"] == 1
    with pytest.raises(HTTPException) as nothing:
        await route.sync_lexicon(route.ProjectRequest(project_id="p1"), USER)
    assert nothing.value.detail["code"] == "nothing_to_sync"

    terms = [*store.lexicon["terms"][:2], {**store.lexicon["terms"][2], "alias": "Eh-lee-see-on"}]
    saved = await route.save_lexicon(route.LexiconTermsRequest(project_id="p1", terms=terms), USER)
    assert saved["version"] == 2 and store.lexicon["updatedBy"] == "PD Kim"

    sent = []

    async def create(name, rules, api_key, description=None):
        sent.append(("create", name, rules))
        return "pd1", "ver1"

    async def set_rules(dictionary_id, rules, api_key):
        sent.append(("set", dictionary_id, rules))
        return "ver2"

    monkeypatch.setattr(route.pronunciation_dictionary, "create", create)
    monkeypatch.setattr(route.pronunciation_dictionary, "set_rules", set_rules)
    first = await route.sync_lexicon(route.ProjectRequest(project_id="p1"), USER)
    assert first == {"version": 2, "terms": 3, "syncedVersion": 2, "rulesCount": 1}
    assert sent[0][0] == "create" and sent[0][1] == "mithril S1" and sent[0][2][0]["alias"] == "Eh-lee-see-on"
    await route.sync_lexicon(route.ProjectRequest(project_id="p1"), USER)
    assert sent[-1][:2] == ("set", "pd1") and pronunciation.locators(store.lexicon)[0]["version_id"] == "ver2"


@pytest.mark.asyncio
async def test_a_reference_sample_is_voiced_in_its_language_and_kept_unapproved(monkeypatch):
    narin = {**profile("name:나린", "v-main"), "languageVoices": {"en": {"voiceId": "v-en"}}}
    store = LexiconStore([narin])
    wire(monkeypatch, store)
    flags(monkeypatch)
    spoken, uploads, booked = [], [], []

    async def synth(text, voice_id, api_key, **kw):
        spoken.append((text, voice_id, kw))
        return b"mp3"

    async def upload(data, key, content_type):
        uploads.append(key)
        return f"https://cdn/{key}"

    async def locators(project_id):
        return []

    class Credits:
        async def record_credit(self, **kwargs):
            booked.append(kwargs)

    monkeypatch.setattr(route, "synthesize_dialogue", synth)
    monkeypatch.setattr(route, "upload_video", upload)
    monkeypatch.setattr(route.rc3_lipsync, "pronunciation_locators", locators)
    monkeypatch.setattr(credits_module, "get_credits_service", lambda: Credits())
    out = await route.make_reference(
        route.ReferenceRequest(project_id="p1", doc_id=narin["docId"], lang="en", text="Hello, I am Narin."), USER
    )
    assert spoken[0] == ("Hello, I am Narin.", "v-en", {"model_id": "eleven_v3", "language_code": "en",
                                                        "pronunciation_dictionary_locators": None})
    assert uploads[0].startswith(f"voice-bible/series/S1/{narin['docId']}/ref/en-neutral-")
    assert booked[0]["job_type"] == "rc3_voice_reference"
    stored = store.by_key("name:나린")["references"]
    assert stored[0]["assetKey"] == out["reference"]["assetKey"] and stored[0]["approvedBy"] is None
    await route.approve_reference(
        route.ReferenceApproveRequest(project_id="p1", doc_id=narin["docId"], asset_key=stored[0]["assetKey"]), USER
    )
    assert store.by_key("name:나린")["references"][0]["approvedBy"] == "PD Kim"


@pytest.mark.asyncio
async def test_the_pd_sets_a_voice_for_one_language(monkeypatch):
    narin = profile("name:나린", "v-main")
    store = LexiconStore([narin])
    wire(monkeypatch, store)
    flags(monkeypatch, language=False)
    with pytest.raises(HTTPException) as off:
        await route.set_voice(route.VoiceRequest(project_id="p1", doc_id=narin["docId"], voice_id="v-en", lang="en"), USER)
    assert off.value.detail["code"] == "voice_language_disabled"
    flags(monkeypatch)
    out = await route.set_voice(
        route.VoiceRequest(project_id="p1", doc_id=narin["docId"], voice_id="v-en", lang="en"), USER
    )
    assert out["version"] == 2 and store.by_key("name:나린")["languageVoices"]["en"]["voiceId"] == "v-en"
    assert out["voiceId"] == "v-main"  # the main voice is untouched


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_gives_the_dictionary_to_the_reference_and_fallback_lines(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "rc3_voice_language_enabled", True)
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Elysion!", "speaker": "C_A", "beats": []})
    locator = [{"pronunciation_dictionary_id": "pd1", "version_id": "ver1"}]
    seen = {}

    async def gender(*a):
        return None

    async def choose(project_id, speaker, g, hashed):
        return "v1", None

    async def locators(project_id):
        return locator

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **kw):
        seen["v3"] = kw.get("options")
        return SimpleNamespace(words=[{"end": 9.0}])

    async def reference_url(*a, **kw):
        seen["ref"] = kw.get("options")
        return "https://ref"

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "pronunciation_locators", locators)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "reference_url", reference_url)
    kwargs = dict(project_id="p1", plan_doc={}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]}, direction_doc={},
                  script={}, duration_sec=5, tmpdir="/tmp", media=None)
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "fits_duration", lambda *a: False)
    too_long = await rc3_lipsync.prepare(**kwargs)
    assert too_long.reason == rc3_lipsync.rc3_dialogue.LINE_TOO_LONG and too_long.v2_options == {"dictionaries": locator}
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "fits_duration", lambda *a: True)
    prepared = await rc3_lipsync.prepare(**kwargs)
    assert seen == {"v3": {"language_code": "en", "dictionaries": locator}, "ref": {"dictionaries": locator}}
    assert prepared.v2_options == {"dictionaries": locator} and prepared.language == {"primary": "en", "secondary": []}


@pytest.mark.asyncio
async def test_a_line_laid_on_a_finished_render_only_has_to_fit_into_it(monkeypatch):
    """2026-12-20: 11.2 s in a 15 s clip was refused by the guess how much slower a render may say it, with the render made."""
    monkeypatch.setattr(rc3_lipsync.get_settings(), "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Elysion!", "speaker": "C_A", "beats": []})
    end = {"sec": 11.24}

    async def none(*a, **kw):
        return None

    async def choose(*a, **kw):
        return "v1", None

    async def v3_line(*a, **kw):
        return SimpleNamespace(words=[{"end": end["sec"]}])

    async def url(*a, **kw):
        return "https://ref"

    for name, made in {"speaker_gender": none, "choose_voice": choose, "v3_line": v3_line, "reference_url": url,
                       "take_reference_url": url}.items():
        monkeypatch.setattr(rc3_lipsync, name, made)
    kwargs = dict(project_id="p1", plan_doc={}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]}, direction_doc={},
                  script={}, duration_sec=15, tmpdir="/tmp", media=None)
    assert (await rc3_lipsync.prepare(**kwargs)).reason == rc3_lipsync.rc3_dialogue.LINE_TOO_LONG
    assert isinstance(await rc3_lipsync.prepare(**kwargs, rendered=True), rc3_lipsync.Prepared)
    end["sec"] = 14.5  # no room for it in the render
    assert (await rc3_lipsync.prepare(**kwargs, rendered=True)).reason == rc3_lipsync.rc3_dialogue.LINE_TOO_LONG

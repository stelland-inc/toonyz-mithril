"""CC-7 (character consistency audit 2026-12-11, G-05; ``rc4_record_voices_enabled``): clip voices from the speakers'
approved Step 3 records and the Voice Bible.

- the record's voice facts (``app/core/rc4_record_voice.py``): gender composed shared → base age state → own state, the
  age category of the age state, only for an approved person version; the per-job context;
- the service: off reads nothing; no package means no facts;
- ``rc3_lipsync``: the gender (``speaker_gender``, ``listed_voice``) and the Voice Bible's resolve (``choose_voice``) read
  the facts when a job carries them, and are as before when it does not;
- ``rc3_voices.resolve``: a staged character's stage from the record state, a new draft's gender from the record;
- the native references (#1041): with the switch, the Voice Bible voice the plan measured, its profile and record are
  recorded, a voice the Bible refuses is raised (the clip stops), anything else is fail-open as before;
- the clip, re-voice and plan measurement set the facts only with the switch on;
- the 9 Dec audit's S7-1: voice attribution reads a native clip's list of voices instead of raising.

Offline and $0: every provider, store and media call is faked.
"""

from __future__ import annotations

import asyncio
import inspect
import textwrap
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc3_dialogue_record as dialogue_record
from app.core import rc3_voice_identity as identity
from app.core import rc4_record_voice as V  # noqa: N812 - the module under test
from app.services import rc4_record_voice as service
from app.services import rc4_render_pins
from app.workers.handlers import (
    rc3_clip_generation,
    rc3_lipsync,
    rc3_native_audio,
    rc3_video_request_generation,
    rc3_voices,
)
from tests.test_rc3_voice_bible import Store, profile, wire

SWITCH = "rc4_record_voices_enabled"


def entry(**over):
    """An approved person record as the Step 3 package carries it (``rc3_step3_package._entry``)."""
    base = {
        "recordKey": "chr_narin", "kind": "person", "version": 4, "digest": "dg4",
        "facts": {"shared.gender": {"ko": "여성", "en": "female"}},
        "omitted": [],
        "states": {
            "age_child": {"kind": "age", "label": None, "ageCategory": "pre_teen", "modifies": None,
                          "appliesTo": None, "sheet": None},
            "age_adult": {"kind": "age", "label": None, "ageCategory": "young_adult", "modifies": None,
                          "appliesTo": None, "sheet": None},
            "suit": {"kind": "outfit", "label": None, "ageCategory": None, "modifies": "age_adult",
                     "appliesTo": "by_id", "sheet": None},
        },
    }
    base.update(over)
    return base


def package(entries=None, lookup=None):
    return {
        "entries": {"chr_narin": entry()} if entries is None else entries,
        "lookup": lookup if lookup is not None else {
            "C_NARIN_CHILD": {"recordKey": "chr_narin", "stateKey": "age_child", "approved": True},
            "C_NARIN": {"recordKey": "chr_narin", "stateKey": "age_adult", "approved": True},
            "C_NARIN_SUIT": {"recordKey": "chr_narin", "stateKey": "suit", "approved": True},
        },
    }


# --- the record's voice facts -------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())


def test_facts_of_an_approved_person_state():
    got = V.speaker_facts(package(), "C_NARIN_CHILD")
    assert got == {"recordKey": "chr_narin", "stateKey": "age_child", "version": 4, "digest": "dg4",
                   "gender": "female", "ageCategory": "pre_teen"}
    assert V.speaker_facts(package(), "C_NARIN")["ageCategory"] == "young_adult"


def test_a_state_that_modifies_an_age_state_takes_that_age_and_its_own_gender_wins():
    facts = {"shared.gender": {"ko": "여성", "en": "female"}, "states.suit.gender": {"ko": "남성", "en": "MALE"}}
    got = V.speaker_facts(package({"chr_narin": entry(facts=facts)}), "C_NARIN_SUIT")
    assert got["ageCategory"] == "young_adult" and got["stateKey"] == "suit" and got["gender"] == "male"
    base_gender = {"shared.gender": {"en": "female"}, "states.age_adult.gender": {"en": "male"}}
    assert V.speaker_facts(package({"chr_narin": entry(facts=base_gender)}), "C_NARIN_SUIT")["gender"] == "male"


def test_an_omitted_state_gender_leaves_no_gender():
    # A state's gender that does not count (a suggestion, an open conflict) leaves it unknown for that state, as a look
    # field does (``rc4_approved_look.compose``): the voice then falls back to today's source, never to a guess.
    got = V.speaker_facts(package({"chr_narin": entry(omitted=["states.age_child.gender"])}), "C_NARIN_CHILD")
    assert got["gender"] is None
    assert V.speaker_facts(package({"chr_narin": entry(omitted=["states.age_child.gender"])}), "C_NARIN")["gender"] == (
        "female")


@pytest.mark.parametrize("change", [
    {"facts": {}},
    {"facts": {"shared.gender": {"ko": "모름"}}},
    {"facts": {"shared.gender": {"en": "unknown"}}},
])
def test_no_usable_gender_is_none_and_the_rest_stays(change):
    got = V.speaker_facts(package({"chr_narin": entry(**change)}), "C_NARIN")
    assert got["gender"] is None and got["recordKey"] == "chr_narin" and got["ageCategory"] == "young_adult"


@pytest.mark.parametrize("pkg,script_id", [
    (package(), "C_NOBODY"),
    (package(lookup={"C_NARIN": {"recordKey": "chr_narin", "stateKey": "age_adult", "approved": False}}), "C_NARIN"),
    (package(lookup={"C_NARIN": {"recordKey": None, "stateKey": "age_adult", "approved": True}}), "C_NARIN"),
    (package(lookup={"C_NARIN": {"recordKey": "chr_gone", "stateKey": "age_adult", "approved": True}}), "C_NARIN"),
    (package(lookup={"C_NARIN": {"recordKey": "chr_narin", "stateKey": "nope", "approved": True}}), "C_NARIN"),
    (package({"chr_narin": entry(kind="prop")}), "C_NARIN"),
    (package({"chr_narin": entry(states={"bad": {"modifies": "bad"}})},
             {"C_X": {"recordKey": "chr_narin", "stateKey": "bad", "approved": True}}), "C_X"),
    (package({"chr_narin": entry(states={"o": {"modifies": "missing"}})},
             {"C_X": {"recordKey": "chr_narin", "stateKey": "o", "approved": True}}), "C_X"),
    (None, "C_NARIN"),
])
def test_what_is_not_an_approved_person_state_has_no_facts(pkg, script_id):
    assert V.speaker_facts(pkg, script_id) is None


def test_facts_of_lists_every_approved_person_id():
    got = V.facts_of(package())
    assert sorted(got) == ["C_NARIN", "C_NARIN_CHILD", "C_NARIN_SUIT"]
    assert V.facts_of(None) == {} and V.facts_of({"lookup": {"C_A": {}}}) == {}


def test_the_job_context():
    assert V.current() is None and V.of("C_NARIN") is None
    assert V.gender_of("C_NARIN", "male") == "male" and V.trace("C_NARIN") is None
    facts = V.facts_of(package())
    with V.use(facts):
        assert V.current() is facts
        assert V.gender_of("C_NARIN", "male") == "female"
        assert V.gender_of("C_OTHER", "male") == "male"
        assert V.gender_of(None, "male") == "male"
        assert V.trace("C_NARIN") == {"recordKey": "chr_narin", "stateKey": "age_adult", "version": 4,
                                      "ageCategory": V.of("C_NARIN").get("ageCategory")}
        with V.use(None):
            assert V.current() is None
        assert V.current() is facts
    assert V.current() is None
    with V.use({"C_NARIN": {**facts["C_NARIN"], "gender": None}}):
        assert V.gender_of("C_NARIN", "male") == "male"


# --- the service --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_service_off_reads_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)

    async def package_for(*a):
        raise AssertionError("read with the switch off")

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    assert await service.facts_for(object(), "p", "r") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expected", [((None, "NOT_OPTED_IN"), {}), ("raise", {}),
                                             ((package(), None), "facts")])
async def test_service_on(monkeypatch, answer, expected):
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        if answer == "raise":
            raise RuntimeError("down")
        return answer

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    got = await service.facts_for(object(), "p", "r")
    assert got == (V.facts_of(package()) if expected == "facts" else expected)


# --- rc3_lipsync -------------------------------------------------------------------------------------------------------


class _Converter:
    def __init__(self, glossary):
        self.glossary = glossary

    async def get_data(self, project_id):
        return {"glossary": self.glossary}


EUNHO_UNKNOWN = [{"type": "CHARACTER", "name": "은호", "role": "supporting",
                  "variants": [{"id": "C_EUNHO", "gender": "unknown"}]},
                 {"type": "CHARACTER", "name": "나린", "role": "main",
                  "variants": [{"id": "C_NARIN", "gender": "female"}]}]
EUNHO_MALE = {"C_EUNHO": {"recordKey": "chr_eunho", "stateKey": "age_adult", "version": 2, "digest": "d",
                          "gender": "male", "ageCategory": "young_adult"}}


@pytest.mark.asyncio
async def test_speaker_gender_prefers_the_approved_record(monkeypatch):
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: _Converter(EUNHO_UNKNOWN))
    assert await rc3_lipsync.speaker_gender("p", "C_EUNHO") is None  # the glossary says "unknown"
    with V.use(EUNHO_MALE):
        assert await rc3_lipsync.speaker_gender("p", "C_EUNHO") == "male"
        assert await rc3_lipsync.speaker_gender("p", "C_NARIN") == "female"


@pytest.mark.asyncio
async def test_speaker_gender_falls_back_when_the_glossary_cannot_be_read(monkeypatch):
    class Broken:
        async def get_data(self, project_id):
            raise RuntimeError("down")

    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: Broken())
    assert await rc3_lipsync.speaker_gender("p", "C_EUNHO") is None
    with V.use(EUNHO_MALE):
        assert await rc3_lipsync.speaker_gender("p", "C_EUNHO") == "male"


@pytest.mark.asyncio
async def test_listed_voice_hashes_with_the_approved_gender(monkeypatch):
    seen = []

    async def context(project_id):
        return {"C_EUNHO": "female"}, {}, {}

    def voice_for_speaker(ref, gender=None, age=None):
        seen.append(gender)
        return f"v-{gender}"

    monkeypatch.setattr(rc3_lipsync, "read_voice_context", context)
    monkeypatch.setattr(rc3_lipsync, "voice_for_speaker", voice_for_speaker)
    monkeypatch.setattr(rc3_lipsync, "glossary_age", lambda project_id, speaker: asyncio.sleep(0))
    assert await rc3_lipsync.listed_voice("p", "C_EUNHO") == "v-female"
    with V.use(EUNHO_MALE):
        assert await rc3_lipsync.listed_voice("p", "C_EUNHO") == "v-male"
    assert seen == ["female", "male"]


@pytest.mark.asyncio
async def test_choose_voice_gives_the_bible_the_facts_only_when_the_job_has_them(monkeypatch):
    calls = []

    async def resolve(project_id, speaker, *rest):
        calls.append(rest)
        return rc3_voices.Choice("bible-voice", {"key": "name:은호", "status": "approved"})

    monkeypatch.setattr(get_settings(), "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(get_settings(), "rc3_voice_identity_enabled", False)
    monkeypatch.setattr(rc3_voices, "resolve", resolve)
    assert (await rc3_lipsync.choose_voice("p", "C_EUNHO", None, "hashed"))[0] == "bible-voice"
    with V.use(EUNHO_MALE):
        await rc3_lipsync.choose_voice("p", "C_EUNHO", "male", "hashed")
        await rc3_lipsync.choose_voice("p", "C_NOBODY", None, "hashed")
    assert calls == [(), (EUNHO_MALE["C_EUNHO"],), ()]


# --- rc3_voices.resolve -------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_draft_takes_the_record_gender(monkeypatch):
    store = Store()
    wire(monkeypatch, store, glossary=EUNHO_UNKNOWN, masters=[])
    picked = []

    def pick_voice(name, gender, used, age=None):
        picked.append(gender)
        return f"pool-{gender}"

    monkeypatch.setattr(rc3_voices, "pick_voice", pick_voice)
    choice = await rc3_voices.resolve("p1", "C_EUNHO", EUNHO_MALE["C_EUNHO"])
    assert choice.voice_id == "pool-male" and picked == ["male"]
    assert store.by_key("name:은호")["traits"]["genderPresentation"] == "male"


@pytest.mark.asyncio
async def test_without_facts_a_new_draft_is_as_before(monkeypatch):
    store = Store()
    wire(monkeypatch, store, glossary=EUNHO_UNKNOWN, masters=[])
    picked = []
    monkeypatch.setattr(rc3_voices, "pick_voice", lambda name, gender, used, age=None: picked.append(gender) or "pool")
    await rc3_voices.resolve("p1", "C_EUNHO")
    assert picked == [None] and "genderPresentation" not in store.by_key("name:은호").get("traits", {})


@pytest.mark.asyncio
async def test_an_existing_profile_is_found_whatever_the_record_gender(monkeypatch):
    store = Store([profile("name:은호", "voice-approved", status="approved")])
    wire(monkeypatch, store, glossary=EUNHO_UNKNOWN, masters=[])
    choice = await rc3_voices.resolve("p1", "C_EUNHO", EUNHO_MALE["C_EUNHO"])
    assert choice.voice_id == "voice-approved"


HANA = [{"type": "CHARACTER", "name": "하나", "role": "main", "variants": [
    {"id": "C_HANA_CHILD", "gender": "female", "ageCategory": "pre_teen"},
    {"id": "C_HANA_PRESENT", "gender": "female", "ageCategory": "young_adult"}]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("stages,record_age,key", [
    (True, "young_adult", "name:하나#age:young_adult"),  # the record state's age, a stage the character has
    (True, "teenager", "name:하나#age:pre_teen"),  # review H-1: an age with no stage of its own never names a profile
    (True, "not-an-age", "name:하나#age:pre_teen"),
    (True, None, "name:하나#age:pre_teen"),
    (False, "young_adult", "name:하나"),  # stages off: one profile, whatever the record says
])
async def test_a_staged_character_speaks_with_its_record_state_age(monkeypatch, stages, record_age, key):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", stages)
    store = Store()
    wire(monkeypatch, store, glossary=HANA, masters=[])
    facts = {"recordKey": "chr_hana", "stateKey": "s", "version": 1, "digest": "d", "gender": None,
             "ageCategory": record_age}
    choice = await rc3_voices.resolve("p1", "C_HANA_CHILD", facts)
    assert choice.profile["key"] == key


# --- the native references ----------------------------------------------------------------------------------------------


class _Media:
    async def run_ffmpeg(self, args, label):
        open(args[-1], "wb").write(b"joined")  # the joined reference is the command's last argument


def _found():
    return {"lines": [{"beat_id": "B1", "speaker": "C_NARIN", "text": "안녕"},
                      {"beat_id": "B2", "speaker": "C_EUNHO", "text": "응"},
                      {"beat_id": "B3", "speaker": "C_NARIN", "text": "가자"}]}


def _native_world(monkeypatch, tmp_path, *, choose=None, listed=None):
    calls = {"voiced_lines": 0, "choose": [], "plan": []}

    async def voiced_lines(project_id, found):
        calls["voiced_lines"] += 1
        return [SimpleNamespace(beat_id=line["beat_id"], voice_id=f"pick-{line['speaker']}") for line in found["lines"]]

    async def listed_voice(project_id, speaker):
        return (listed or {}).get(speaker, f"listed-{speaker}")

    async def speaker_gender(project_id, speaker):
        return V.gender_of(speaker, None)

    async def choose_voice(project_id, speaker, gender, hashed, **kw):
        calls["choose"].append((speaker, gender, hashed, kw))
        if choose:
            return await choose(speaker)
        return f"bible-{speaker}", {"key": f"name:{speaker}", "status": "approved", "version": 3}

    async def voice_plan(project_id, text, voice_id, prof):
        calls["plan"].append((text, voice_id))
        return f"{voice_id}-ko", "ko", {}, None

    async def v2_line(project_id, text, voice_id, api_key, path, on_tts):
        open(path, "wb").write(b"x")
        return f"h{voice_id}{text}"

    async def upload_video(data, key, content_type):
        return None

    monkeypatch.setattr(rc3_lipsync, "voiced_lines", voiced_lines)
    monkeypatch.setattr(rc3_lipsync, "listed_voice", listed_voice)
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", speaker_gender)
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose_voice)
    monkeypatch.setattr(rc3_lipsync, "voice_plan", voice_plan)
    monkeypatch.setattr(rc3_lipsync, "v2_line", v2_line)
    monkeypatch.setattr(rc3_native_audio, "upload_video", upload_video)
    monkeypatch.setattr(rc3_native_audio, "get_video_url", lambda key: f"https://x/{key}")
    return calls


async def _prepare(tmp_path, **kw):
    return await rc3_native_audio.prepare_references(
        project_id="p", found=_found(), labels={"C_NARIN": "나린", "C_EUNHO": "은호"}, tmpdir=str(tmp_path),
        media=_Media(), api_key="k", **kw)


@pytest.mark.asyncio
async def test_off_the_native_voices_are_the_1033_picks(monkeypatch, tmp_path):
    calls = _native_world(monkeypatch, tmp_path)
    refs = await _prepare(tmp_path)
    assert [(r.speaker, r.voice_id, r.profile, r.record) for r in refs] == [
        ("C_NARIN", "pick-C_NARIN", None, None), ("C_EUNHO", "pick-C_EUNHO", None, None)]
    assert calls["voiced_lines"] == 1 and calls["choose"] == []


@pytest.mark.asyncio
async def test_on_the_native_voices_are_the_bible_voices_in_the_line_language(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "rc3_voice_identity_enabled", False)
    calls = _native_world(monkeypatch, tmp_path)
    facts = {**EUNHO_MALE, "C_NARIN": {**EUNHO_MALE["C_EUNHO"], "recordKey": "chr_narin", "gender": "female"}}
    with V.use(facts):
        refs = await _prepare(tmp_path, record_voices=True, acknowledged={"name:x": {"version": 1}})
    assert [(r.speaker, r.voice_id) for r in refs] == [("C_NARIN", "bible-C_NARIN-ko"), ("C_EUNHO", "bible-C_EUNHO-ko")]
    assert refs[1].profile == {"key": "name:C_EUNHO", "status": "approved", "version": 3}
    assert refs[1].record == {"recordKey": "chr_eunho", "stateKey": "age_adult", "version": 2,
                              "ageCategory": "young_adult"}  # CC-7 fix pass: the life stage too
    assert [(s, g, h, kw) for s, g, h, kw in calls["choose"]] == [
        ("C_NARIN", "female", "listed-C_NARIN", {}), ("C_EUNHO", "male", "listed-C_EUNHO", {})]
    assert calls["plan"][0] == ("안녕 가자", "bible-C_NARIN") and calls["voiced_lines"] == 0  # L-1: the joined lines


@pytest.mark.asyncio
async def test_with_voice_identity_the_run_acknowledgements_are_passed(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "rc3_voice_identity_enabled", True)
    calls = _native_world(monkeypatch, tmp_path)
    ack = {"name:x": {"version": 1}}
    await _prepare(tmp_path, record_voices=True, acknowledged=ack)
    assert all(kw == {"acknowledged": ack} for *_, kw in calls["choose"])


@pytest.mark.asyncio
async def test_a_voice_the_bible_refuses_stops_instead_of_letting_seedance_choose(monkeypatch, tmp_path):
    async def refuse(speaker):
        raise identity.VoiceNotAllowedError(speaker, identity.DRAFT)

    _native_world(monkeypatch, tmp_path, choose=refuse)
    with pytest.raises(identity.VoiceNotAllowedError):
        await _prepare(tmp_path, record_voices=True)


@pytest.mark.asyncio
async def test_any_other_failure_is_fail_open_as_before(monkeypatch, tmp_path):
    async def broken(speaker):
        raise RuntimeError("tts down")

    _native_world(monkeypatch, tmp_path, choose=broken)
    assert await _prepare(tmp_path, record_voices=True) == []


@pytest.mark.asyncio
async def test_a_speaker_with_no_listed_voice_is_left_to_seedance(monkeypatch, tmp_path):
    _native_world(monkeypatch, tmp_path, listed={"C_EUNHO": None})
    refs = await _prepare(tmp_path, record_voices=True)
    assert [r.speaker for r in refs] == ["C_NARIN"]


@pytest.mark.asyncio
async def test_no_key_or_no_speaker_prepares_nothing(monkeypatch, tmp_path):
    calls = _native_world(monkeypatch, tmp_path)
    refs = await rc3_native_audio.prepare_references(
        project_id="p", found=_found(), labels={}, tmpdir=str(tmp_path), media=_Media(), api_key="",
        record_voices=True)
    assert refs == [] and calls["choose"] == []


# --- the clip, re-voice and plan --------------------------------------------------------------------------------------


def test_voice_trace_adds_only_what_is_known():
    ref = SimpleNamespace(profile=None, record=None)
    assert rc3_clip_generation._voice_trace(ref) == {}
    ref = SimpleNamespace(profile={"key": "k"}, record={"recordKey": "r"})
    assert rc3_clip_generation._voice_trace(ref) == {"profile": {"key": "k"}, "record": {"recordKey": "r"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_clip_job_carries_the_facts_only_with_the_switch(monkeypatch, on):
    seen, reads = [], []

    async def generate_in(job, ids, plan_id, shot_id, update_clip, tmpdir):
        seen.append(V.current())
        return {}

    async def facts_for(runs, project_id, run_id):
        reads.append((project_id, run_id))
        return EUNHO_MALE

    monkeypatch.setattr(rc3_clip_generation.settings, SWITCH, on)
    monkeypatch.setattr(rc3_clip_generation, "_generate_in", generate_in)
    monkeypatch.setattr(service, "facts_for", facts_for)
    monkeypatch.setattr(rc3_clip_generation, "get_rc3_run_service", lambda: object())
    await rc3_clip_generation._generate(SimpleNamespace(id="j"), ("p", "r", "d", "s"), "pl", "SH1", None)
    assert seen == ([EUNHO_MALE] if on else [None]) and reads == ([("p", "r")] if on else [])
    assert V.current() is None


def _src(func) -> str:
    return textwrap.dedent(inspect.getsource(func))


def test_the_clip_stops_with_voice_not_approved_when_the_bible_refuses():
    src = _src(rc3_clip_generation._generate_in)
    at = src.index("native_refs = [] if first_frame else await rc3_native.prepare_references(")
    tail = src[at:at + 1600]
    assert '**({"record_voices": True, "acknowledged": plan_doc.get("voiceAcknowledged")}' in tail
    assert "if record_voices else {})" in tail
    assert "except rc3_voice_identity.VoiceNotAllowedError as refused:" in tail
    assert "rc3_voice_identity.VOICE_NOT_APPROVED" in tail and "chain=False" in tail


def test_the_revoice_and_the_plan_gate_and_measurement_carry_the_same_facts():
    revoice = _src(rc3_clip_generation._revoice_job)
    assert "with rc4_record_voice.use(voice_facts):\n            fields = await _revoice_in(" in revoice
    assert "if rc4_record_voice_service.enabled(settings) else None" in revoice
    plan = inspect.getsource(rc3_video_request_generation)
    assert plan.count("rc4_record_voice_service.facts_for(") == 1  # one read for the gate and the measurement
    read = plan.index("rc4_record_voice_service.facts_for(")
    gate = plan.index("found = await rc3_voices.lookup(project_id, speakers)")
    drafts = plan.index("await rc3_voices.draft_script_voices(project_id, run, missing)")
    measure = plan.index("measured = await rc3_lipsync.measure_lines(")
    assert read < gate < drafts < measure
    assert "with rc4_record_voice.use(voice_facts):" in plan[read:gate]
    assert "with rc4_record_voice.use(voice_facts):" in plan[drafts:measure]
    assert "if rc4_record_voice_service.enabled(settings) else None" in plan[read:read + 200]


# --- S7-1: attribution of a native clip's voices -----------------------------------------------------------------------


def _line(speaker, role=dialogue_record.LIPSYNC):
    return {"lineId": "L1", "role": role, "speaker": speaker, "clipShotId": "SH1"}


def _clip(voice):
    return {"shotId": "SH1", "status": "done", "lipsyncVoice": voice}


@pytest.mark.parametrize("voice,speaker,bible,codes", [
    ([{"speaker": "C_A", "voiceId": "v", "profile": {"key": "k"}}], "C_A", True, []),
    ([{"speaker": "C_B", "voiceId": "v"}, {"speaker": "C_A", "voiceId": "w", "profile": {"k": 1}}], "C_A", True, []),
    ([{"speaker": "C_A", "voiceId": "v"}], "C_A", True, [dialogue_record.NO_BIBLE_VOICE]),
    ([{"speaker": "C_A", "voiceId": "v"}], "C_A", False, []),
    # Phase B review L-3: another speaker's entry is not this speaker's voice; the clip recorded none for C_A.
    ([{"speaker": "C_B", "voiceId": "v"}], "C_A", False, [dialogue_record.VOICE_NOT_FOUND]),
    ([], "C_A", True, []),
    (["junk"], "C_A", True, []),
    ({"speaker": "C_A", "profile": {"k": 1}}, "C_A", True, []),
    ({"speaker": "C_B"}, "C_A", True, [dialogue_record.VOICE_SPEAKER_MISMATCH]),
    (None, "C_A", True, []),
])
def test_attribution_reads_a_list_of_voices_and_a_single_one(voice, speaker, bible, codes):
    out = dialogue_record.attribution({"lines": [_line(speaker)]}, [_clip(voice)], bible=bible)
    assert [o["code"] for o in out] == codes


# --- review fixes (H-1, M-2, L-4) ---------------------------------------------------------------------------------------


HANA_FACTS = {"C_HANA_CHILD": {"recordKey": "chr_hana", "stateKey": "s", "version": 1, "digest": "d", "gender": None,
                               "ageCategory": "young_adult"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("facts", [None, HANA_FACTS])
async def test_h1_the_gate_looks_up_the_profile_the_voice_resolves(monkeypatch, facts):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", True)
    store = Store([profile("name:하나#age:pre_teen", "v-child"), profile("name:하나#age:young_adult", "v-adult")])
    wire(monkeypatch, store, glossary=HANA, masters=[])
    with V.use(facts):
        found = await rc3_voices.lookup("p1", ["C_HANA_CHILD"])
        choice = await rc3_voices.resolve("p1", "C_HANA_CHILD", V.of("C_HANA_CHILD"))
    assert found["C_HANA_CHILD"]["characterKey"] == choice.profile["key"]
    assert choice.voice_id == ("v-adult" if facts else "v-child")


@pytest.mark.asyncio
@pytest.mark.parametrize("approved", ["young_adult", "pre_teen"])
async def test_h1_gate_verdict_equals_the_native_verdict(monkeypatch, approved):
    """The plan's gate and the clip's native voice, through the real Voice Bible, under the same record facts."""
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", True)
    monkeypatch.setattr(get_settings(), "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(get_settings(), "rc3_voice_identity_enabled", True)
    store = Store([profile("name:하나#age:pre_teen", "v-child", status="approved" if approved == "pre_teen" else "draft"),
                   profile("name:하나#age:young_adult", "v-adult",
                           status="approved" if approved == "young_adult" else "draft")])
    wire(monkeypatch, store, glossary=HANA, masters=[])

    async def listed(project_id, speaker):
        return "listed"

    async def gender(project_id, speaker):
        return None

    async def plan(project_id, text, voice_id, prof):
        return voice_id, "ko", {}, None

    monkeypatch.setattr(rc3_lipsync, "listed_voice", listed)
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "voice_plan", plan)
    groups = {"C_HANA_CHILD": [{"beat_id": "B1", "speaker": "C_HANA_CHILD", "text": "응"}]}
    with V.use(HANA_FACTS):
        found = await rc3_voices.lookup("p1", ["C_HANA_CHILD"])
        blocked = identity.gate(found, {})
        try:
            voices = await rc3_native_audio._bible_voices("p1", groups, {})
            refused = False
        except identity.VoiceNotAllowedError:
            refused = True
    assert bool(blocked) == refused == (approved != "young_adult")
    if not refused:
        assert voices["C_HANA_CHILD"][0] == "v-adult"


@pytest.mark.asyncio
async def test_m2_a_draft_made_inside_a_job_takes_the_record_gender(monkeypatch):
    store = Store()
    wire(monkeypatch, store, glossary=EUNHO_UNKNOWN, masters=[])
    monkeypatch.setattr(rc3_voices, "pick_voice", lambda name, gender, used, age=None: f"pool-{gender}")
    with V.use(EUNHO_MALE):
        choice = await rc3_voices.resolve("p1", "C_EUNHO")  # no explicit facts: the gate's drafts call it this way
    assert choice.voice_id == "pool-male" and store.by_key("name:은호")["traits"]["genderPresentation"] == "male"


@pytest.mark.asyncio
async def test_l4_a_package_that_cannot_be_read_for_voices_gives_no_facts(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        return {"lookup": {"C_A": {"recordKey": "k", "stateKey": "s", "approved": True}},
                "entries": {"k": {"kind": "person", "states": "not-a-map"}}}, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    assert await service.facts_for(object(), "p", "r") == {}

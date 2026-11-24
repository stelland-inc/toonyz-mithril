"""Audio V2 (intent rc3-lines-are-voiced-with-one-word): a line's delivery from its performance."""

from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from app.core import rc3_scene_graph, voice_bible
from app.core import rc3_voice_performance as vp
from app.prompts import rc3_staging
from app.services import tts
from app.workers.handlers import rc3_lipsync, rc3_voices


def perf(start="neutral.calm", end="fear.panic", intensity=3, reacts_to=None, line=None):
    return {
        "entity_id": "C_NARIN", "role": "speaker", "intent": "warn him", "nuance": end,
        "start_nuance": start, "end_nuance": end, "intensity": intensity, "gaze": "C_EUNHO",
        "reacts_to": reacts_to, "line": line,
    }


GRAPH = {
    "scene": {
        "entry": {"characters": [{"entity_id": "C_NARIN", "name": "Narin", "present": True, "zone": "Z1",
                                  "condition": ""}], "props": [], "openings": []},
        "geography": {"zones": [{"zone_id": "Z1", "description": "hall"}], "openings": []},
        "shots": [
            {"shot_id": "SH1", "in_frame": [{"entity_id": "C_NARIN"}], "events": [], "performances": [perf()]},
            {"shot_id": "SH2", "in_frame": [{"entity_id": "C_NARIN"}],
             "events": [{"verb": "injure", "actor": "C_NARIN", "target": "C_NARIN"}],
             "performances": [perf(line={"addressee": "C_EUNHO", "conceal": None, "pace": "fast", "loudness": "shout"})]},
        ],
    }
}
DOC = {"sceneGraphs": {"S01": {"graph": GRAPH}}, "sceneGraphDigest": "d", "directionDigest": "d"}


def compile_(text, performance, **kw):
    return vp.compile_line(text, performance, voice_id="v1", model="eleven_v3", **kw)


# --- the compiler ------------------------------------------------------------------------------


def test_segments_are_sentences_or_two_clauses_when_one_sentence_changes():
    assert vp.split_segments("Wait. Do not go in!  Please…", False) == ["Wait.", "Do not go in!", "Please…"]
    assert vp.split_segments("I was fine, until I saw it", True) == ["I was fine,", "until I saw it"]
    assert vp.split_segments("I really do not know this", True) == ["I really do", "not know this"]
    assert vp.split_segments("No way", True) == ["No way"]
    assert vp.split_segments("one two three four", False) == ["one two three four"]


def test_a_gradual_shift_changes_at_the_middle_and_repeated_tags_are_written_once():
    d = compile_("It is fine. It is fine. Run!", perf(intensity=3))
    assert [s["nuance"] for s in d.segments] == ["neutral.calm", "neutral.calm", "fear.panic"]
    assert d.spoken == "[calm] It is fine. It is fine. [panicked] Run!"
    assert d.voice_settings is None  # nothing asks the voice to move: its own settings stay


def test_a_reaction_changes_after_the_first_segment_with_hidden_feeling_loudness_and_condition():
    line = {"addressee": "C_EUNHO", "conceal": "fear.dread", "pace": "normal", "loudness": "whisper"}
    d = compile_("Stay here. Do not move. Please.",
                 perf(start="smile.masking", end="smile.masking", reacts_to="SH1#0", line=line),
                 condition="bruised cheek, injured")
    assert d.segments[0]["tags"] == ["forced cheer", "voice trembling slightly", "whispers", "in pain"]
    assert d.spoken == "[forced cheer][voice trembling slightly][whispers][in pain] Stay here. Do not move. Please."
    shifted = compile_("Stay here. Do not move. Please.", perf(reacts_to="SH1#0"))
    assert [s["nuance"] for s in shifted.segments] == ["neutral.calm", "fear.panic", "fear.panic"]
    one = compile_("No way", perf(reacts_to="SH1#0"))
    assert one.spoken == "[panicked] No way"  # a reaction that cannot split is the reaction


def test_settings_follow_pace_and_the_profiles_expressiveness():
    fast = {"addressee": "all", "conceal": None, "pace": "fast", "loudness": "normal"}
    assert compile_("Go.", perf(line=fast)).voice_settings == {"speed": 1.1}
    assert compile_("Go.", perf(), expressiveness="robust").voice_settings == {"stability": 1.0}
    assert compile_("Go.", perf(intensity=4), expressiveness="creative").voice_settings == {"stability": 0.0}
    assert compile_("Go.", perf(intensity=3), expressiveness="creative").voice_settings is None
    assert compile_("Go.", perf(intensity=5), expressiveness="natural").voice_settings is None


def test_the_seed_and_key_are_stable_and_follow_the_delivery():
    a, b = compile_("Run!", perf()), compile_("Run!", perf())
    assert a.seed == b.seed and a.key == b.key and 0 <= a.seed <= 4294967295 and a.key.startswith("perf1:")
    # One gradual sentence is voiced in its start nuance, so only a change that reaches the spoken
    # text or settings makes a new take.
    assert compile_("Run!", perf(end="anger.open")).seed == a.seed
    other = compile_("Run! Now!", perf(end="anger.open"))
    assert other.seed != compile_("Run! Now!", perf()).seed and other.key != a.key
    assert vp.compile_line("Run!", perf(), voice_id="v2", model="eleven_v3").seed != a.seed
    assert a.record()["sources"]["end"] == "fear.panic"


def test_nothing_to_direct_gives_none():
    assert compile_("Hello.", None) is None
    assert compile_("Hello.", None, condition="injured").spoken == "[in pain] Hello."
    neutral = compile_("Hello.", perf(start="neutral.attentive", end="neutral.attentive"))
    assert neutral.spoken == "Hello."  # a performance with no tag word leaves the text as written


# --- the staging pass --------------------------------------------------------------------------


def test_the_staging_call_carries_line_fields_only_with_performances():
    template, schema, validator = rc3_staging.staging_bundle(True, True, voice=True)
    assert template.id == "rc3_staging_performance_transitions_voice"
    assert rc3_staging.staging_bundle(True, False, voice=True)[0].id == "rc3_staging_performance_voice"
    assert rc3_staging.staging_bundle(False, True, voice=True)[0].id == "rc3_staging_transitions"
    assert rc3_staging.staging_bundle(True, True)[0].id == "rc3_staging_performance_transitions"
    item = schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["performances"]["items"]
    assert "line" in item["required"]
    check = Draft202012Validator(item["properties"]["line"])
    assert not list(check.iter_errors(None))
    assert not list(check.iter_errors({"addressee": "self", "conceal": "fear.dread", "pace": "slow", "loudness": "soft"}))
    assert list(check.iter_errors({"addressee": "self", "conceal": None, "pace": "brisk", "loudness": "soft"}))
    assert "VOICE\nFor the performance" in template.render()


def test_the_speakers_condition_comes_from_the_scene_state_after_the_shot():
    assert rc3_scene_graph.condition_of(DOC, "SH1", "C_NARIN") == ""
    assert rc3_scene_graph.condition_of(DOC, "SH2", "C_NARIN") == "injured"
    assert rc3_scene_graph.condition_of({**DOC, "sceneGraphDigest": "old"}, "SH2", "C_NARIN") == ""


# --- the voice path ----------------------------------------------------------------------------


def gates(monkeypatch, on=True):
    settings = rc3_lipsync.get_settings()
    for name in ("rc3_voice_performance_enabled", "rc3_performance_enabled", "rc3_scene_graph_enabled"):
        monkeypatch.setattr(settings, name, on)
    return settings


def test_line_delivery_needs_its_gate_and_reads_the_shot(monkeypatch):
    job = {"job_id": "J2", "shot_ids": ["SH2"]}
    gates(monkeypatch, on=False)
    assert rc3_lipsync.line_delivery(DOC, job, "C_NARIN", "Run. Now!", "v1", None) is None
    gates(monkeypatch)
    d = rc3_lipsync.line_delivery(DOC, job, "C_NARIN", "Run. Now!", "v1", {"expressiveness": "robust"})
    assert d.spoken == "[calm][shouting][in pain] Run. [panicked][shouting][in pain] Now!"
    assert d.voice_settings == {"speed": 1.1, "stability": 1.0}


@pytest.mark.asyncio
async def test_tts_sends_settings_and_seed_only_when_given(monkeypatch):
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
    await tts.synthesize_dialogue("hi", "v1", "k")
    await tts.synthesize_dialogue("hi", "v1", "k", voice_settings={"speed": 1.1}, seed=7)
    assert bodies[0] == {"text": "hi", "model_id": "eleven_multilingual_v2"}
    assert bodies[1] == {"text": "hi", "model_id": "eleven_multilingual_v2", "voice_settings": {"speed": 1.1}, "seed": 7}


@pytest.mark.asyncio
async def test_v3_line_voices_the_delivery_under_its_own_cache_key(monkeypatch):
    calls, keys = [], []

    async def synth(text, voice_id, api_key, model_id=None, **kw):
        calls.append((text, kw))
        return b"mp3"

    async def get_cache(project_id, cache_hash):
        keys.append(cache_hash)
        return None

    async def nothing(*a, **k):
        return None

    async def words(*a, **k):
        return [{"text": "Run", "start": 0.0, "end": 0.4}]

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_cache", get_cache)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_cache", nothing)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_transcript", nothing)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_transcript", nothing)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", words)
    d = compile_("Run. Now!", perf(line={"addressee": "all", "conceal": None, "pace": "fast", "loudness": "normal"}))
    await rc3_lipsync.v3_line("p1", "Run. Now!", "v1", d.key, "k", delivery=d)
    await rc3_lipsync.v3_line("p1", "Run. Now!", "v1", "[angry]", "k")
    assert calls[0] == (d.spoken, {"voice_settings": {"speed": 1.1}, "seed": d.seed})
    assert calls[1][0] == "[angry] Run. Now!" and "seed" not in calls[1][1]
    assert keys[0] != keys[1]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_voices_the_compiled_delivery_unless_the_pd_set_a_tag(monkeypatch):
    settings = gates(monkeypatch)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run. Now!", "speaker": "C_NARIN", "beats": []})
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "fits_duration", lambda *a: True)
    seen = []

    async def gender(*a):
        return "female"

    async def choose(project_id, speaker, g, hashed):
        return "v1", {"key": "name:Narin", "expressiveness": "natural"}

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **kw):
        seen.append((tag, kw.get("delivery")))
        return SimpleNamespace(words=[{"end": 1.0}])

    async def reference_url(*a, **_):
        return "https://ref"

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "reference_url", reference_url)
    kwargs = dict(project_id="p1", plan_job={"job_id": "J2", "shot_ids": ["SH2"]}, direction_doc=DOC, script={},
                  duration_sec=5, tmpdir="/tmp", media=None)
    prepared = await rc3_lipsync.prepare(plan_doc={}, **kwargs)
    tag, delivery = seen[-1]
    assert delivery is not None and tag == delivery.key == prepared.tag
    assert prepared.delivery["spoken"] == delivery.spoken and prepared.delivery["seed"] == delivery.seed

    pd = await rc3_lipsync.prepare(plan_doc={"dialogueDelivery": {"J2": "sighing"}}, **kwargs)
    assert seen[-1] == ("[sighing]", None) and pd.delivery is None


@pytest.mark.asyncio
async def test_speech_timing_measures_the_same_delivery(monkeypatch):
    settings = gates(monkeypatch)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run. Now!", "speaker": "C_NARIN", "beats": []})
    tags = []

    async def gender(*a):
        return "female"

    async def choose(project_id, speaker, g, hashed):
        return "v1", None

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **kw):
        tags.append((tag, kw.get("delivery")))
        return SimpleNamespace(words=[{"end": 1.2}])

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    out = await rc3_lipsync.measure_lines(project_id="p1", plan_jobs=[{"job_id": "J2", "shot_ids": ["SH2"]}],
                                          direction_doc=DOC, script={})
    expected = rc3_lipsync.line_delivery(DOC, {"shot_ids": ["SH2"]}, "C_NARIN", "Run. Now!", "v1", None)
    assert tags[0][0] == expected.key and out["SH2"]["lineSec"] == 1.2


def test_expressiveness_is_a_profile_setting_without_a_new_version():
    p = {"characterKey": "name:Narin", "version": 3, "voice": {"providerVoiceId": "v1", "model": "eleven_v3"}}
    out = voice_bible.with_traits(p, {}, None, "creative")
    assert out["voice"] == {"providerVoiceId": "v1", "model": "eleven_v3", "expressiveness": "creative"}
    assert out["version"] == 3
    with pytest.raises(voice_bible.Refused) as refused:
        voice_bible.with_traits(p, {}, None, "wild")
    assert refused.value.code == "bad_expressiveness"
    assert rc3_voices.profile_ref({**out, "docId": "d"})["expressiveness"] == "creative"

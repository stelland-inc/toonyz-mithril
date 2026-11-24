"""Batch 7, intent rc3-episodes-are-silent-between-lines: mouths, voice tags and the sound bed."""

import asyncio
import copy
import os
from types import SimpleNamespace

import pytest

from app.core import lipsync_warp, rc3_sound_plan, video_cut
from app.prompts.rc3_performance_lexicon import LEXICON, TTS_TAGS, tts_tag
from app.prompts.rc3_shot_rules import NOBODY_SPEAKS, named_speak_prompt
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_lipsync, rc3_sound
from app.workers.handlers.rc3_lipsync import Skipped
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import _applied, lip  # noqa: F401
from tests.test_rc3_direction_handler import _process, direction_reply  # noqa: F401
from tests.test_rc3_direction_handler import env as direction_env  # noqa: F401
from tests.test_rc3_staging import open_door, staging_reply


def perf(entity_id, start, end, intensity=3):
    return {"entity_id": entity_id, "role": "actor", "intent": "", "nuance": end, "start_nuance": start,
            "end_nuance": end, "intensity": intensity, "gaze": "", "reacts_to": None}


def graphs():
    """SC1 and SC2 in the alley at night (one bed), SC3 there at dawn; SC1 has Mira's arc."""
    sc1 = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [open_door()]})
    sc1["scene"]["shots"][0]["performances"] = [perf("P1", "cognition.realisation", "fear.dread")]
    sc1["scene"]["shots"][1]["performances"] = [perf("P1", "fear.dread", "fear.panic", 4)]
    sc2 = staging_reply("SC2", ("SH3", "SH4"))
    sc3 = staging_reply("SC3", ("SH5",))
    sc3["scene"]["look"]["time_of_day"] = "dawn"
    return {s["scene"]["scene_id"]: {"graph": s, "violations": [], "error": None} for s in (sc1, sc2, sc3)}


DIRECTION = {"shots": [{"shot_id": f"SH{i}", "scene_id": sc} for i, sc in
                       ((1, "SC1"), (2, "SC1"), (3, "SC2"), (4, "SC2"), (5, "SC3"))]}


def doc(digest="dd"):
    return {"direction": DIRECTION, "directionDigest": "dd", "sceneGraphDigest": digest, "sceneGraphs": graphs()}


# --- the voice and the mouths --------------------------------------------------------------


def test_every_nuance_has_a_voice_tag_entry_and_barely_shown_ones_get_none():
    assert set(TTS_TAGS) == set(LEXICON)
    assert tts_tag("fear.panic", 4) == "panicked"
    assert tts_tag("fear.panic", 1) is None
    assert tts_tag("neutral.attentive", 3) is None
    assert tts_tag("nope", 3) is None and tts_tag(None, 3) is None


def test_the_speakers_nuance_becomes_the_voice_tag_and_the_pd_tag_still_wins(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(settings, "rc3_performance_enabled", True)
    job = {"shot_ids": ["SH2"]}
    assert rc3_lipsync.performance_tag(doc(), job, "P1") == "panicked"
    assert rc3_lipsync.performance_tag(doc(), job, "P2") is None
    assert rc3_lipsync.performance_tag(doc(digest="old"), job, "P1") is None
    assert lipsync_warp.delivery_tag(None, "panicked") == "[panicked]"
    assert lipsync_warp.delivery_tag("[whispering]", "panicked") == "[whispering]"
    monkeypatch.setattr(settings, "rc3_performance_enabled", False)
    assert rc3_lipsync.performance_tag(doc(), job, "P1") is None


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_asks_the_voice_for_the_performance_tag(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(settings, "rc3_performance_enabled", True)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run!", "speaker": "P1", "beats": []})
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, "voice-1"))

    async def no_gender(project_id, speaker):
        return None

    tags = []

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts, **_):
        tags.append(tag)
        raise RuntimeError("stop here")

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", no_gender)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job={"job_id": "J2", "shot_ids": ["SH2"]}, direction_doc=doc(),
        script={}, duration_sec=5, tmpdir="/tmp", media=None,
    )
    assert tags == ["[panicked]"]


def test_named_speaker_line_and_the_name_fallbacks():
    assert named_speak_prompt("Prompt.", "도와줘!", "Mira") == (
        "Prompt.; Mira speaks: {도와줘!}; everyone else keeps their mouth closed"
    )
    with_sheet = {**doc(), "assetSources": {"CHAR:P9": {"name": "Eunho"}}}
    assert clip_handler._speaker_name(with_sheet, "SH1", "P1") == "Mira"
    assert clip_handler._speaker_name(with_sheet, "SH1", "P9") == "Eunho"
    assert clip_handler._speaker_name(with_sheet, "SH1", "P7") == "the speaker"


@pytest.mark.asyncio
async def test_with_the_gate_the_speaker_is_named_and_a_silent_shot_closes_every_mouth(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(clip_handler.settings, "rc3_mouth_rules_enabled", True)
    lip.runs.direction["assetSources"]["CHAR:C_A"] = {"name": "Ara"}

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    await clip_handler.process_rc3_clip("clip-SH1")
    assert FakeSeedance.instances[-1].submits[0][0].prompt.endswith(
        "; Ara speaks: {도와줘!}; everyone else keeps their mouth closed"
    )

    for result in (None, Skipped("multi_speaker")):
        lip.fakes.prepare_result = result
        await clip_handler.process_rc3_clip("clip-SH1")
        prompt = FakeSeedance.instances[-1].submits[0][0].prompt
        assert prompt.endswith(f"\n{NOBODY_SPEAKS}") and "speaks: {" not in prompt


# --- the sound plan ------------------------------------------------------------------------


def test_the_plan_has_a_bed_per_place_and_time_a_cue_per_arc_and_foley_from_events():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    sc1, sc2, sc3 = plan["scenes"]
    assert sc1["shot_ids"] == ["SH1", "SH2"]
    assert sc1["ambience"] == {
        "key": "a narrow wet alley|night", "place": "a narrow wet alley", "time": "night",
        "prompt": "Ambient background sound of a narrow wet alley, night: steady room tone and distant "
                  "surroundings. No music, no voices, no footsteps.",
    }
    assert sc1["music"]["mood"] == "mysterious and searching, building to ominous and tense"
    assert (sc1["music"]["from"], sc1["music"]["to"]) == ("cognition.realisation", "fear.panic")
    assert sc1["foley"] == [{"shot_id": "SH1", "verb": "open", "prompt": "a rusted back door opening", "event": "SH1#0"}]
    assert sc2["ambience"]["key"] == sc1["ambience"]["key"] and sc2["music"] is None
    assert sc3["ambience"]["key"] == "a narrow wet alley|dawn"
    assert rc3_sound_plan.sound_plan(doc()) == plan
    assert rc3_sound_plan.sound_plan(doc(digest="old")) is None
    assert rc3_sound_plan.mood("smile.sinister") == "dark and sinister"


def test_segments_share_a_bed_across_scenes_and_a_clip_outside_the_plan_breaks_it():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    laid = rc3_sound_plan.segments(plan, ["SH1", "SH2", "SH3", "SH4", "SH5", "X9", "SH5"], [5, 5, 4, 4, 6, 3, 2])
    assert [(b["key"], b["start"], b["length"]) for b in laid["beds"]] == [
        ("a narrow wet alley|night", 0, 18),
        ("a narrow wet alley|dawn", 18, 6),
        ("a narrow wet alley|dawn", 27, 2),
    ]
    assert [(m["scene_id"], m["start"], m["length"]) for m in laid["music"]] == [("SC1", 0, 10)]
    assert rc3_sound_plan.segments(None, ["SH1"], [5]) == {"beds": [], "music": [], "foley": [], "vocal": []}


# --- the mix -------------------------------------------------------------------------------


def test_the_mix_ducks_music_under_the_dialogue_and_copies_the_video():
    bed = video_cut.SoundLayer("bed.mp3", 0.0, 18.0, video_cut.BED_VOLUME, loop=True)
    cue = video_cut.SoundLayer("music.mp3", 2.5, 10.0, video_cut.MUSIC_VOLUME, music=True)
    args = video_cut.sound_mix_args("cut.mp4", [bed, cue], "out.mp4")
    assert args[:10] == ["-y", "-hide_banner", "-i", "cut.mp4", "-stream_loop", "-1", "-i", "bed.mp3", "-i", "music.mp3"]
    graph = args[args.index("-filter_complex") + 1]
    assert graph.startswith("[0:a]asplit=2[dlg][key];")
    assert "atrim=0.000:10.000" in graph and "adelay=2500:all=1[s1]" in graph
    assert "[s1]anull[mus];[mus][key]sidechaincompress" in graph and "[s0]anull[bed]" in graph
    assert graph.endswith(
        "[dlg][bed][duck]amix=inputs=3:normalize=0:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]"
    )
    assert args[args.index("-c:v") + 1] == "copy" and args[-1] == "out.mp4"

    beds_only = video_cut.sound_mix_args("cut.mp4", [bed, bed], "out.mp4")
    graph = beds_only[beds_only.index("-filter_complex") + 1]
    assert graph.startswith("[0:a]anull[dlg];") and "sidechaincompress" not in graph
    assert "[s0][s1]amix=inputs=2:normalize=0:duration=longest[bed]" in graph
    with pytest.raises(ValueError):
        video_cut.sound_mix_args("cut.mp4", [], "out.mp4")


# --- rendering and caching -----------------------------------------------------------------


@pytest.fixture
def sound(monkeypatch, tmp_path):
    state = SimpleNamespace(store={}, beds=[], music=[], booked=[], tmp=str(tmp_path))

    async def download(key):
        if key not in state.store:
            raise KeyError(key)
        return state.store[key]

    async def upload(key, data, content_type=None):
        state.store[key] = data
        return f"https://cdn/{key}"

    async def render_bed(prompt, api_key):
        state.beds.append(prompt)
        return b"BED"

    async def render_music(prompt, length_sec, api_key):
        state.music.append((prompt, length_sec))
        return b"MUSIC"

    async def book(job, provider_id, cost, estimated=False):
        state.booked.append((provider_id, round(cost, 4), estimated))

    monkeypatch.setattr(rc3_sound.s3, "download_binary_object", download)
    monkeypatch.setattr(rc3_sound.s3, "upload_binary_object", upload)
    monkeypatch.setattr(rc3_sound, "render_bed", render_bed)
    monkeypatch.setattr(rc3_sound, "render_music", render_music)
    monkeypatch.setattr(rc3_sound, "book_rc3_cost", book)
    monkeypatch.setattr(rc3_sound.get_settings(), "elevenlabs_api_key", "k")
    return state


@pytest.mark.asyncio
async def test_each_bed_and_cue_is_rendered_once_and_reused_on_the_next_cut(sound):
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    shots, lengths = ["SH1", "SH2", "SH3", "SH4", "SH5"], [5, 5, 4, 4.5, 6]
    layers, report = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=shots, durations=lengths, tmpdir=sound.tmp
    )
    assert len(sound.beds) == 2 and sound.music == [(plan["scenes"][0]["music"]["prompt"], 10)]
    assert report == {"beds": 2, "music": 1, "foley": 0, "rendered": 3, "reused": 0, "costUsd": 0.105}
    assert sound.booked == [("elevenlabs", 0.04, True), ("elevenlabs", 0.04, True), ("elevenlabs", 0.025, True)]
    assert [(lay.start, lay.length, lay.loop, lay.music) for lay in layers] == [
        (0, 18.5, True, False), (18.5, 6, True, False), (0, 10, False, True),
    ]
    assert all(key.startswith("rc3/p1/sound/") for key in sound.store)

    _, again = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=shots, durations=lengths, tmpdir=sound.tmp
    )
    assert (again["rendered"], again["reused"], again["costUsd"]) == (0, 3, 0.0) and len(sound.beds) == 2


@pytest.mark.asyncio
async def test_without_a_key_an_uncached_sound_is_an_error(sound, monkeypatch):
    monkeypatch.setattr(rc3_sound.get_settings(), "elevenlabs_api_key", "")
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    with pytest.raises(RuntimeError, match="no ElevenLabs API key"):
        await rc3_sound.lay_sound(job=None, project_id="p1", plan=plan, shot_ids=["SH1"], durations=[5], tmpdir=sound.tmp)


@pytest.mark.asyncio
async def test_the_elevenlabs_requests(monkeypatch):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def no_limit(provider):
        yield

    monkeypatch.setattr(rc3_sound, "distributed_rate_limit", no_limit)
    sent = []

    class Client:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, params, headers, json):
            sent.append((url, params, headers, json))
            status = 401 if json.get("text") == "bad" else 200
            return SimpleNamespace(status_code=status, content=b"mp3", text="invalid_api_key")

    monkeypatch.setattr(rc3_sound.httpx, "AsyncClient", Client)
    assert await rc3_sound.render_bed("rain on a roof", "k") == b"mp3"
    assert await rc3_sound.render_music("tense strings", 12, "k") == b"mp3"
    (bed_url, params, headers, bed_body), (music_url, _, _, music_body) = sent
    assert bed_url.endswith("/v1/sound-generation") and params == {"output_format": "mp3_44100_128"}
    assert headers["xi-api-key"] == "k"
    assert bed_body == {"text": "rain on a roof", "duration_seconds": 20.0, "loop": True,
                        "prompt_influence": 0.5, "model_id": "eleven_text_to_sound_v3"}
    assert music_url.endswith("/v1/music")
    assert music_body == {"prompt": "tense strings", "music_length_ms": 12000, "force_instrumental": True,
                          "model_id": "music_v1"}
    with pytest.raises(RuntimeError, match="401"):
        await rc3_sound.render_bed("bad", "k")
    assert rc3_sound.music_length(1.2) == 3 and rc3_sound.music_length(10.01) == 11
    assert rc3_sound.music_length(9999) == 600


# --- the handlers --------------------------------------------------------------------------


def _cut_env(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    direction_doc = {**doc(), "direction": {"shots": DIRECTION["shots"][:2]}}

    async def get_direction(*ids):
        return direction_doc

    cut_env.runs.get_direction = get_direction
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_sound_bed_enabled", True)
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")]))
    return cut_env


@pytest.mark.asyncio
async def test_the_cut_lays_the_sound_bed_and_ships_unmixed_when_it_fails(monkeypatch):
    cut_env = _cut_env(monkeypatch)
    laid = []

    async def lay_sound(**kwargs):
        laid.append(kwargs)
        layer = video_cut.SoundLayer("/tmp/bed.mp3", 0.0, 10.0, video_cut.BED_VOLUME, loop=True)
        return [layer], {"beds": 1, "music": 0, "rendered": 1, "reused": 0, "costUsd": 0.04}

    monkeypatch.setattr(cut_handler.rc3_sound, "lay_sound", lay_sound)
    await cut_handler.process_rc3_cut("cut-1234567890")

    cut = cut_env.runs.cut()
    assert cut["status"] == "completed"
    assert cut["soundBed"] == {"beds": 1, "music": 0, "rendered": 1, "reused": 0, "costUsd": 0.04,
                               "mixed": True, "error": None}
    assert laid[0]["shot_ids"] == ["SH1", "SH2"] and laid[0]["project_id"] == cut_env.job.project_id
    assert "loudnorm" in cut_env.ffmpeg_args[cut_env.ffmpeg_args.index("-filter_complex") + 1]

    async def broken(**kwargs):
        raise RuntimeError("ElevenLabs /sound-generation answered 401")

    monkeypatch.setattr(cut_handler.rc3_sound, "lay_sound", broken)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    cut = cut_env.runs.cut()
    assert cut["status"] == "completed" and cut["soundBed"]["mixed"] is False
    assert "401" in cut["soundBed"]["error"]


@pytest.mark.asyncio
async def test_without_the_gate_the_cut_has_no_sound_bed(monkeypatch):
    cut_env = _cut_env(monkeypatch)
    monkeypatch.setattr(cut_handler.get_settings(), "rc3_sound_bed_enabled", False)
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert "soundBed" not in cut_env.runs.cut()


@pytest.mark.asyncio
async def test_the_staging_stores_the_sound_plan_with_the_gate(direction_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(direction_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(direction_handler.settings, "rc3_sound_bed_enabled", True)

    async def no_source(run):
        return []

    monkeypatch.setattr(direction_handler, "_source_paragraphs", no_source)
    reply = copy.deepcopy(staging_reply("SC1", ("SH1",)))
    await _process(direction_env, [direction_reply(), reply])
    plan = direction_env.runs.doc["soundPlan"]
    assert [s["ambience"]["key"] for s in plan["scenes"]] == ["a narrow wet alley|night"]


# --- #1057 owner decisions (2026-11-24): #1044's music bed owns the cut's music and its loudness ---------------------


@pytest.mark.asyncio
async def test_with_the_music_bed_no_music_cue_is_rendered_paid_or_laid(sound):
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    layers, report = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=["SH1", "SH2", "SH3", "SH4", "SH5"],
        durations=[5, 5, 4, 4.5, 6], tmpdir=sound.tmp, music=False,
    )
    assert sound.music == [] and not any(lay.music for lay in layers) and len(sound.beds) == 2
    assert report["musicSkipped"] == {"cues": 1, "reason": "music_bed"}
    assert all(provider == "elevenlabs" and cost == 0.04 for provider, cost, _ in sound.booked)


def test_the_mix_can_leave_the_loudness_to_the_music_pass():
    bed = video_cut.SoundLayer("/tmp/bed.mp3", 0.0, 10.0, video_cut.BED_VOLUME, loop=True)
    graph = lambda args: args[args.index("-filter_complex") + 1]  # noqa: E731
    assert "loudnorm" in graph(video_cut.sound_mix_args("cut.mp4", [bed], "out.mp4"))
    quiet = graph(video_cut.sound_mix_args("cut.mp4", [bed], "out.mp4", loudnorm=False))
    assert "loudnorm" not in quiet and quiet.endswith("aresample=48000[aout]")


@pytest.mark.asyncio
async def test_with_the_music_bed_rc4_mixes_first_the_bed_goes_last_and_the_master_pass_is_skipped(monkeypatch):
    cut_env = _cut_env(monkeypatch)
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_music_enabled", True)
    monkeypatch.setattr(settings, "rc3_master_loudness_enabled", True)
    cut_env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/music/trk-1.mp3"}}
    job = cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")])
    job.rc3_cut_music = {"track_id": "trk-1", "muted_shot_ids": []}
    cut_env.install(job)
    laid = []

    async def lay_sound(**kwargs):
        laid.append(kwargs)
        layer = video_cut.SoundLayer("/tmp/bed.mp3", 0.0, 10.0, video_cut.BED_VOLUME, loop=True)
        return [layer], {"beds": 1, "music": 0, "rendered": 1, "reused": 0, "costUsd": 0.04}

    async def no_master(*args):
        raise AssertionError("the master pass must not run on a cut with the music bed")

    monkeypatch.setattr(cut_handler.rc3_sound, "lay_sound", lay_sound)
    monkeypatch.setattr(cut_handler, "_master", no_master)
    await cut_handler.process_rc3_cut("cut-1234567890")

    cut = cut_env.runs.cut()
    assert cut["status"] == "completed" and laid[0]["music"] is False
    render, mix, music = (args for args, _ in cut_env.ffmpeg_runs)
    assert "amix" not in render[render.index("-filter_complex") + 1]  # no bed in the render graph
    assert "loudnorm" not in mix[mix.index("-filter_complex") + 1]  # rc4's mix leaves the loudness
    assert os.path.basename(music[music.index("-i") + 1]).startswith("premusic")
    assert "measured_I=-20.0" in music[music.index("-filter_complex") + 1] and len(cut_env.measure_runs) == 1
    assert cut["loudness"] == {"skipped": "music_bed", "error": None}
    assert cut["music"] == {"trackId": "trk-1", "mutedShotIds": []}

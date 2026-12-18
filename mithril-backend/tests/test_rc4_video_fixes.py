"""Steps 6-7 audit, 2026-12-19, the small fixes: the pictures 06 sees (gap 4), the sound made twice (gap 7), the room
sound one clip could cancel (gap 8), a clip continued from a remade clip (gap 13) and the money held back (gap 14).
Offline, $0."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core import rc3_sound_plan, rc3_video
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_video_request_handler as vt
from tests.test_audio_v7 import DIRECTION as V7_DIRECTION
from tests.test_audio_v7 import DOC as V7_DOC
from tests.test_rc3_foley import graphs
from tests.test_rc3_sound import DIRECTION
from tests.test_rc3_transitions import _chain_env
from tests.test_rc4_render_c08_video_request_keyframes import _run, env  # noqa: F401

# --- gap 4: the motion writer sees the approved pictures on OpenAI too ------------------------------------------------


def _openai(env, monkeypatch):  # noqa: F811
    env.runs.run["model"] = {"provider": "openai", "model": "gpt-test"}
    monkeypatch.setattr(rc3_calls, "stage_route", lambda stage, provider, model, task=None: SimpleNamespace(
        task=stage, provider=provider, model=model, reasoning_effort=None, verbosity=None))


@pytest.mark.asyncio
async def test_an_openai_run_sends_06_the_approved_pictures(env, monkeypatch):  # noqa: F811
    _openai(env, monkeypatch)
    call = await _run(env, monkeypatch, on=True)
    (content,) = call["prompt"]
    assert len(content["parts"]) == 2 and env.downloads == ["https://cdn/SH1.png"]
    record = env.runs.doc["keyframeInput"]
    assert [s["shotId"] for s in record["sent"]] == ["SH1"] and "notSent" not in record


@pytest.mark.asyncio
async def test_only_a_call_on_gemini_needs_the_gemini_key(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(vt.handler.settings, "gemini_api_key", "")
    refused = await vt._process(env, [vt.generation_reply()])
    assert refused["status"] == "failed" and env.provider.calls == []
    assert env.queue.failures[-1][1] == "No Gemini API key configured"
    _openai(env, monkeypatch)
    assert (await vt._process(env, [vt.generation_reply()]))["status"] == "completed"


# --- gap 7: what the clip already made is not laid again --------------------------------------------------------------


def test_a_clip_with_its_own_sound_gets_no_second_effect_or_breath():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    args = (plan, ["SH1", "SH2"], [5.0, 5.0], {"SH1#0": 2.0})
    assert len(rc3_sound_plan.segments(*args)["foley"]) == 1
    assert rc3_sound_plan.segments(*args, own_effects=frozenset({"SH1"}))["foley"] == []
    assert len(rc3_sound_plan.segments(*args, own_effects=frozenset({"SH2"}))["foley"]) == 1
    v7 = rc3_sound_plan.plan_from_graphs(V7_DIRECTION, V7_DOC["sceneGraphs"])
    args = (v7, ["SH1", "SH2"], [5.0, 4.0], {"SH1#0": 2.0, "SH2#0": 1.0})
    every = rc3_sound_plan.segments(*args)["vocal"]
    quiet = rc3_sound_plan.segments(*args, own_voices=frozenset({"SH1"}))["vocal"]
    assert quiet == [c for c in every if c["start"] >= 5.0] and 0 < len(quiet) < len(every)


@pytest.mark.asyncio
async def test_the_cut_tells_the_sound_which_clips_made_their_own(monkeypatch):
    asked = {}

    async def lay_sound(**kwargs):
        asked["effects"] = kwargs["own_effects"]
        return [], {}

    async def lay_vocals(**kwargs):
        asked["voices"] = kwargs["own_voices"]
        return [], {}

    monkeypatch.setattr(cut_handler.rc3_sound, "lay_sound", lay_sound)
    monkeypatch.setattr(cut_handler.rc3_sound, "lay_vocals", lay_vocals)

    async def get_direction(*ids):
        return V7_DOC
    clips = {"SH1": {"audioSource": "native", "spokenLine": "C_A\thi"}, "SH2": {"audioSource": "native"},
             "SH3": {"audioSource": None, "spokenLine": "C_A\thi"}, "SH4": {"audioSource": "native", "lipsyncStatus": "applied"}}
    await cut_handler._lay_sound(SimpleNamespace(id="j", project_id="p"), ("p", "r", "d"),
                                 SimpleNamespace(get_direction=get_direction), [], [], "o.mp4", "/tmp", 1.0,
                                 vocal=True, clips_by_shot=clips)
    assert asked == {"effects": {"SH1", "SH2", "SH4"}, "voices": {"SH1", "SH4"}}


# --- gap 8: one clip with voice samples does not cancel the room sound of the film ------------------------------------


@pytest.mark.asyncio
async def test_a_clip_with_a_list_of_voices_is_placed_and_so_are_the_others(monkeypatch):
    async def get_direction(*ids):
        return V7_DOC
    clip = cut_handler.video_cut.CutClip("a.mp4", 5.0, True)
    requested = [{"shot_id": "SH1"}] * 4 + [{"shot_id": "SH2"}]
    by_shot = {"SH1": {"lipsyncVoice": [{"speaker": "C_A"}]}, "SH2": {"lipsyncVoice": "broken"}}
    runs = SimpleNamespace(get_direction=get_direction)
    out = await cut_handler._with_space(runs, ("p", "r", "d"), requested, by_shot, [clip] * 5)
    assert [(c.reverb, c.pan) for c in out[:4]] == [("large", -0.35)] * 4
    assert out[4] is clip  # it alone keeps its sound as it is


def test_only_a_clip_with_one_speaker_has_a_side():
    speaker = cut_handler._speaker_of
    assert speaker({"lipsyncVoice": {"speaker": "C_A"}}) == "C_A" == speaker({"lipsyncVoice": [{"speaker": "C_A"}]})
    assert speaker({"lipsyncVoice": [{"speaker": "C_A"}, {"speaker": "C_B"}]}) is None
    assert speaker({"lipsyncVoice": {"speaker": "C_A"}, "dialogueLayers": {"placed": [{"speaker": "C_B"}]}}) is None
    assert speaker(None) is speaker({}) is speaker({"lipsyncVoice": []}) is None


# --- gap 13: a clip continued from a remade clip ----------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_chained_clip_records_the_frame_it_opened_on_and_a_redraw_of_its_own_clears_it(monkeypatch):
    state = _chain_env(monkeypatch)
    state.runs.clips["SH1"]["lastFrameKey"] = "sh1-a.last"
    await clip_handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH2"]
    assert (clip["frameMode"], clip["chainedFromFrameKey"]) == ("chain", "sh1-a.last")
    assert rc3_video.chain_current(clip, list(state.runs.clips.values()))
    state.runs.clips["SH1"]["lastFrameKey"] = "sh1-b.last"
    assert not rc3_video.chain_current(clip, list(state.runs.clips.values()))

    state = _chain_env(monkeypatch, kinds=("establishing", "cut_in", "cut_out"))
    state.runs.clips["SH2"].update({"frameMode": "chain", "chainedFrom": "SH1", "chainedFromFrameKey": "sh1-a.last"})
    await clip_handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH2"]["chainedFromFrameKey"] is None


# --- gap 14: money is held back for the renders a clip may really need ------------------------------------------------


def test_a_clip_is_reserved_one_render_and_two_only_with_voice_samples():
    shots = [{"shotId": s, "kind": k} for s, k in (("A", "dialogue"), ("B", "dialogue"), ("C", "action"))]
    plan = {"duration": {"shots": shots}, "plan": {"jobs": [
        {"shot_ids": ["A"], "reference_ids": ["CHAR:P1", "BG:L1"]}, {"shot_ids": ["B"], "reference_ids": ["CHAR:P1", "CHAR:P2"]},
        {"shot_ids": ["C"], "reference_ids": ["CHAR:P2"]}]}}
    frames = [{"shotId": s, "references": [{"assetId": "CHAR:P1"}]} for s in "ABC"]

    def renders(**kw):
        of = rc3_video.native_renders(plan, frames, **{"references": True, "voice_after": True, **kw})
        return [of(s) for s in "ABC"]

    assert renders() == [1, 2, 1]  # B: someone enters, so it keeps the reference mode and its samples
    assert renders(voice_after=False) == [2, 2, 1]
    assert renders(references=False) == renders(references=False, voice_after=False) == [1, 1, 1]
    plan["audioMode"] = "silent_draft"
    assert renders(voice_after=False) == [1, 1, 1]


@pytest.mark.asyncio
async def test_a_dialogue_clip_that_fits_the_money_left_is_made(monkeypatch):
    """On 4 December two clips were refused with the money unspent: three renders were held for each."""
    state = clip_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_throughput_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "elevenlabs_api_key", "")
    jobs = state.runs.plan["plan"]["jobs"]
    state.runs.plan["duration"] = {"shots": [{"shotId": j["shot_ids"][0], "kind": "dialogue"} for j in jobs]}
    own = next(j["request_duration_sec"] for j in jobs if j["shot_ids"][0] == "SH1")
    state.runs.plan["budgetUsd"] = own * clip_handler.settings.rc3_clip_reserve_usd_per_sec * 1.5
    for clip in state.runs.clips.values():
        clip["costUsd"] = None
    result = await clip_handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"


# --- gap 1: a continued shot stays on its approved picture when the clip before ended elsewhere ------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize(("ssim", "image", "mode", "reason"), [
    ("0.91", "https://cdn/sh1.last.jpg", "chain", None),
    ("0.50", "https://cdn/sh1.last.jpg", "chain", None),
    ("0.31", "https://cdn/SH2.png", "first_frame", "chain_drifted"),
    (None, "https://cdn/SH2.png", "first_frame", "chain_drifted"),  # it could not be compared
])
async def test_a_continued_shot_opens_on_the_last_picture_only_while_it_matches(monkeypatch, ssim, image, mode, reason):
    state = _chain_env(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc4_chain_match_enabled", True)
    asked = []

    async def similarity(last, keyframe):
        asked.append((last, keyframe))
        return None if ssim is None else float(ssim)

    monkeypatch.setattr(clip_handler, "_chain_similarity", similarity)
    state.runs.clips["SH2"] = {**(state.runs.clips.get("SH2") or {}), "chainedFromFrameKey": "k/earlier.jpg"}
    await clip_handler.process_rc3_clip("clip-SH2")
    assert asked == [("https://cdn/sh1.last.jpg", "https://cdn/SH2.png")]
    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    clip = state.runs.clips["SH2"]
    assert request.bind_frames is True and request.image_url == image
    assert (clip["frameMode"], clip["frameModeReason"]) == (mode, reason)
    assert clip["chainSimilarity"] == (None if ssim is None else float(ssim))
    assert clip["chainedFromFrameKey"] is None


@pytest.mark.asyncio
async def test_two_pictures_that_cannot_be_read_are_not_a_match(monkeypatch):
    async def broken(args):
        raise RuntimeError("no ffmpeg")

    class Client:
        def __init__(self, **kwargs): ...
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args): ...
        async def get(self, url):
            return SimpleNamespace(content=b"x", raise_for_status=lambda: None)

    monkeypatch.setattr(clip_handler.httpx, "AsyncClient", Client)
    monkeypatch.setattr(clip_handler, "_ffmpeg_log", broken)
    assert await clip_handler._chain_similarity("https://cdn/a.jpg", "https://cdn/b.png") is None

    async def log(args):
        assert args[3].endswith("0.img") and args[5].endswith("1.img")
        return "SSIM Y:0.4 All:0.62 (4.2)"

    monkeypatch.setattr(clip_handler, "_ffmpeg_log", log)
    assert await clip_handler._chain_similarity("https://cdn/a.jpg", "https://cdn/b.png") == 0.62

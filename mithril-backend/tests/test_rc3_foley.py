"""Batch 17, intent rc3-foley-has-no-timing: Foley timed by the clip check and laid in the cut."""

from types import SimpleNamespace

import pytest

from app.core import rc3_sound_plan, rc3_visual_qa, video_cut
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_sound
from tests import test_rc3_visual_qa as vqa
from tests.test_rc3_sound import DIRECTION, graphs, sound  # noqa: F401


def test_the_clip_check_asks_when_each_sound_making_event_happens_only_with_the_gate():
    items = rc3_visual_qa.clip_checklist(vqa.doc(), "SH1", timing=True)
    timing = [i for i in items if i["kind"] == "timing"]
    assert [(i["event"], i["expect"]) for i in timing] == [("SH1#0", "yes")]
    assert timing[0]["question"].startswith("Does this happen in the clip: Mira opens a rusted back door?")
    assert not [i for i in rc3_visual_qa.clip_checklist(vqa.doc(), "SH1") if i["kind"] == "timing"]
    assert rc3_visual_qa.reply_errors({"answers": [{"id": "q1", "answer": "yes", "seen": "", "seconds": 1.5}]}) == []


def test_event_times_keep_only_yes_answers_with_a_time():
    items = [{"id": "q1", "kind": "timing", "event": "SH1#0"}, {"id": "q2", "kind": "timing", "event": "SH1#1"},
             {"id": "q3", "kind": "timing", "event": "SH1#2"}, {"id": "q4", "kind": "cast"}]
    answers = [{"id": "q1", "answer": "yes", "seconds": 1.8}, {"id": "q2", "answer": "no", "seconds": 2},
               {"id": "q3", "answer": "yes"}, {"id": "q4", "answer": "yes", "seconds": 3}]
    assert rc3_visual_qa.event_times({"items": items, "answers": answers}) == {"SH1#0": 1.8}
    assert rc3_visual_qa.event_times(None) == {}


def test_foley_is_laid_at_the_timed_moment_after_trim_and_speed():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    laid = rc3_sound_plan.segments(plan, ["SH1", "SH2"], [5, 5], {"SH1#0": 2.5}, [1.0, 0.0], [1.0, 1.0])
    assert laid["foley"] == [{"event": "SH1#0", "prompt": "a rusted back door opening", "start": 1.5}]
    fast = rc3_sound_plan.segments(plan, ["SH2", "SH1"], [5, 4], {"SH1#0": 2.5}, [0.0, 1.0], [1.0, 2.0])
    assert fast["foley"][0]["start"] == 5.75  # SH1 starts at 5 s; (2.5 - 1) / 2
    cut_away = rc3_sound_plan.segments(plan, ["SH1"], [5], {"SH1#0": 2.5}, [3.0], [1.0])
    assert cut_away["foley"] == []  # the moment was trimmed off


def test_a_foley_layer_keeps_its_attack():
    hit = video_cut.SoundLayer("door.mp3", 1.5, 2.0, video_cut.FOLEY_VOLUME, fade=video_cut.FOLEY_FADE_SEC)
    graph = video_cut.sound_mix_args("cut.mp4", [hit], "out.mp4")
    graph = graph[graph.index("-filter_complex") + 1]
    assert "afade=t=in:st=0:d=0.020" in graph and "adelay=1500:all=1" in graph


@pytest.mark.asyncio
async def test_each_cue_is_rendered_once_short_and_not_looped(sound, monkeypatch):  # noqa: F811
    rendered = []

    async def render_foley(prompt, api_key):
        rendered.append(prompt)
        return b"FOLEY"

    monkeypatch.setattr(rc3_sound, "render_foley", render_foley)
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    layers, report = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=["SH1", "SH2"], durations=[5, 5], tmpdir=sound.tmp,
        event_times={"SH1#0": 2.0}, trims_in=[0.0, 0.0], rates=[1.0, 1.0],
    )
    foley = [lay for lay in layers if lay.fade == video_cut.FOLEY_FADE_SEC]
    assert rendered == ["a rusted back door opening"] and report["foley"] == 1
    assert [(lay.start, lay.length, lay.loop) for lay in foley] == [(2.0, 2.0, False)]
    assert ("elevenlabs", 0.004, True) in sound.booked


@pytest.mark.asyncio
async def test_the_foley_request(monkeypatch):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def no_limit(provider):
        yield

    monkeypatch.setattr(rc3_sound, "distributed_rate_limit", no_limit)
    sent = []

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, params, headers, json):
            sent.append(json)
            return SimpleNamespace(status_code=200, content=b"mp3", text="")

    monkeypatch.setattr(rc3_sound.httpx, "AsyncClient", Client)
    await rc3_sound.render_foley("a door slam", "k")
    assert sent == [{"text": "a door slam", "duration_seconds": 2.0, "loop": False, "prompt_influence": 0.6,
                     "model_id": "eleven_text_to_sound_v3"}]


def test_the_cut_uses_event_times_only_from_the_draw_it_cuts():
    check = {"items": [{"id": "q1", "kind": "timing", "event": "SH1#0"}],
             "answers": [{"id": "q1", "answer": "yes", "seconds": 1.0}]}
    clips = {"SH1": {"videoKey": "k-new", "visualQa": check}, "SH2": {"videoKey": "k2", "visualQa": None}}
    assert cut_handler._event_times([{"shot_id": "SH1", "video_key": "k-new"}, {"shot_id": "SH2"}], clips) == {"SH1#0": 1.0}
    assert cut_handler._event_times([{"shot_id": "SH1", "video_key": "k-old"}], clips) == {}

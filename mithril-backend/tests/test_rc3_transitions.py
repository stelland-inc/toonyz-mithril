"""Batch 5, intent rc3-cuts-have-no-transition-kind: transitions, chaining and dips."""

import copy
import re

import pytest

from app.core import rc3_scene_graph as sg
from app.core import video_cut
from app.models.provider import VideoStatusResult
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_staging import staging_reply


def with_kinds(graph, *kinds):
    graph = copy.deepcopy(graph)
    for shot, kind in zip(graph["scene"]["shots"], kinds):
        shot["transition_in"] = {"kind": kind, "reason": "test"}
    return graph


SHOTS = ("SH1", "SH2", "SH3")


def doc_for(graph):
    return {"directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}}


# --- staging bundle ----------------------------------------------------------------------


def test_bundle_picks_template_and_schema_for_the_gates():
    template, schema, validator = staging_prompt.staging_bundle(False, True)
    assert template is staging_prompt.ACTIVE_RC3_STAGING_TRANSITIONS_PROMPT
    assert "TRANSITIONS" in template.render() and "PERFORMANCE" not in template.render()
    graph = with_kinds(staging_reply("SC1", SHOTS), "establishing", "continuous", "cut_in")
    assert validator(graph) == []
    assert validator(staging_reply("SC1", SHOTS))  # transition_in is required with the gate
    both, both_schema, _ = staging_prompt.staging_bundle(True, True)
    assert both is staging_prompt.ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT
    shot = both_schema["properties"]["scene"]["properties"]["shots"]["items"]
    assert {"performances", "transition_in"} <= set(shot["required"])
    assert staging_prompt.staging_bundle(False, False)[0] is staging_prompt.ACTIVE_RC3_STAGING_PROMPT


# --- rules and helpers -------------------------------------------------------------------


def codes(found):
    return [v["code"] for v in found]


def test_rules_for_scene_openings_continuous_setups_and_outfit_changes():
    assets = [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1"}]
    ok = with_kinds(staging_reply("SC1", SHOTS), "establishing", "continuous", "cut_in")
    assert sg.check(ok, list(SHOTS), assets) == []

    opens = with_kinds(staging_reply("SC1", SHOTS), "continuous", "cut_in", "cut_out")
    assert codes(sg.check(opens, list(SHOTS), assets)) == ["SCENE_OPENS_CONTINUOUS"]

    moved = with_kinds(staging_reply("SC1", SHOTS), "establishing", "continuous", "cut_in")
    moved["scene"]["shots"][1]["camera"]["size"] = "CU"
    assert codes(sg.check(moved, list(SHOTS), assets)) == ["CONTINUOUS_SETUP_CHANGED"]

    # Batch 1: Narin "dresses" mid-action; an outfit change belongs across a time skip.
    dressing = with_kinds(staging_reply("SC1", SHOTS), "establishing", "cut_in", "time_skip")
    dressing["scene"]["shots"][1]["events"] = [
        {"verb": "change_outfit", "actor": "P1", "target": None, "to": None, "outfit": "uniform", "source_refs": ["P1"]}
    ]
    assert codes(sg.check(dressing, list(SHOTS), assets)) == ["OUTFIT_CHANGE_WITHOUT_SKIP"]


def test_transition_into_gives_the_kind_the_shot_before_and_the_chain_depth():
    graph = with_kinds(staging_reply("SC1", ("SH1", "SH2", "SH3", "SH4", "SH5")),
                       "establishing", "continuous", "continuous", "continuous", "continuous")
    doc = doc_for(graph)
    assert sg.transition_into(doc, "SH1") == {"kind": "establishing", "previous": None, "depth": 0}
    assert sg.transition_into(doc, "SH2") == {"kind": "continuous", "previous": "SH1", "depth": 1}
    assert sg.transition_into(doc, "SH5")["depth"] == 4  # past MAX_CHAIN
    assert sg.transition_into({**doc, "directionDigest": "old"}, "SH2") is None


def test_dips_only_into_time_skips_and_dream_exits():
    graph = with_kinds(staging_reply("SC1", SHOTS), "dream_exit", "cut_in", "time_skip")
    assert sg.dip_boundaries(doc_for(graph)) == {"SH1", "SH3"}
    assert sg.dip_boundaries(None) == set()


def test_with_dips_fades_both_sides_and_keeps_the_pds_fades():
    clips = [
        video_cut.CutClip(path=f"/{i}.mp4", source_duration=5, has_audio=False, fade_out=0.8 if i == 0 else None)
        for i in range(3)
    ]
    out = video_cut.with_dips(clips, ["A", "B", "C"], {"B", "C"})
    assert [(c.fade_in, c.fade_out) for c in out] == [(None, 0.8), (0.3, 0.3), (0.3, None)]
    assert video_cut.with_dips(clips, ["A", "B", "C"], set()) == clips


# --- chaining in the clip handler --------------------------------------------------------


def _chain_env(monkeypatch, kinds=("establishing", "continuous", "continuous")):
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.runs.direction.update(doc_for(with_kinds(staging_reply("SC1", SHOTS), *kinds)))
    for frame in state.runs.frames:
        frame["references"] = [{"assetId": "CHAR:P1"}, {"assetId": "BG:L1"}]
        frame["inputReferences"] = None  # merge 2026-11-24: a frame drawn before #1027 currency records no inputs to compare
    state.runs.clips["SH1"].update({"status": "done", "lastFrameUrl": "https://cdn/sh1.last.jpg", "costUsd": 0.6})
    for gate in ("rc3_first_frame_mode_enabled", "rc3_transitions_enabled", "rc3_scene_graph_enabled"):
        monkeypatch.setattr(clip_handler.settings, gate, True)

    async def check_status(self, job_id, api_key):
        return VideoStatusResult(job_id=job_id, status="completed", total_tokens=clip_tests.FakeSeedance.tokens)

    monkeypatch.setattr(clip_tests.FakeSeedance, "check_status", check_status)

    async def no_last_frame(url, key):
        return {}

    monkeypatch.setattr(clip_handler, "_keep_last_frame", no_last_frame)
    state.job.rc3_shot_id = "SH2"
    state.job.id = "clip-SH2"
    state.queue.jobs["clip-SH2"] = state.job
    return state


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_continuous_shot_starts_from_the_previous_clips_last_frame(monkeypatch):
    state = _chain_env(monkeypatch)
    await clip_handler.process_rc3_clip("clip-SH2")
    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.bind_frames is True and request.image_url == "https://cdn/sh1.last.jpg"
    clip = state.runs.clips["SH2"]
    assert (clip["frameMode"], clip["chainedFrom"]) == ("chain", "SH1")


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_cut_or_the_gate_off_starts_from_the_keyframe(monkeypatch):
    state = _chain_env(monkeypatch, kinds=("establishing", "cut_in", "cut_out"))
    await clip_handler.process_rc3_clip("clip-SH2")
    assert clip_tests.FakeSeedance.instances[-1].submits[0][0].image_url == "https://cdn/SH2.png"
    assert state.runs.clips["SH2"]["frameMode"] == "first_frame"

    state = _chain_env(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_transitions_enabled", False)
    await clip_handler.process_rc3_clip("clip-SH2")
    assert clip_tests.FakeSeedance.instances[-1].submits[0][0].image_url == "https://cdn/SH2.png"


# --- dips in the cut handler -------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_cut_dips_into_a_time_skip_only_with_the_gate(monkeypatch):
    env = cut_tests.env.__wrapped__(monkeypatch)
    graph = with_kinds(staging_reply("SC1", ("SH1", "SH2", "SH3")), "establishing", "time_skip", "cut_in")
    direction_doc = doc_for(graph)

    async def get_direction(*ids):
        return direction_doc

    env.runs.get_direction = get_direction
    monkeypatch.setattr(cut_handler.get_settings(), "rc3_transitions_enabled", True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc3_scene_graph_enabled", True)
    env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2"), cut_tests.item("SH3")]))

    await cut_handler.process_rc3_cut("cut-1234567890")

    graph_arg = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    video_fades = re.findall(r"(?<!a)fade=t=(in|out)", graph_arg)
    assert sorted(video_fades) == ["in", "out"]  # SH1 fades out, SH2 fades in

    monkeypatch.setattr(cut_handler.get_settings(), "rc3_transitions_enabled", False)
    await cut_handler.process_rc3_cut("cut-1234567890")
    graph_arg = env.ffmpeg_args[env.ffmpeg_args.index("-filter_complex") + 1]
    assert "fade=t=" not in graph_arg

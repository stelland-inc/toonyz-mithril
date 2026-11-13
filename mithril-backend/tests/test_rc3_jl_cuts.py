"""Batch 18, intent rc3-cuts-never-overlap-dialogue: J and L cuts at dialogue boundaries."""

import pytest

from app.core import rc3_jl_cuts as jl
from app.core import video_cut
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import doc_for, with_kinds


def clip(path, duration=5.0, **edits):
    return video_cut.CutClip(path=path, source_duration=duration, has_audio=True, **edits)


SHOTS = ["SH1", "SH2"]


def test_an_l_cut_goes_to_the_listener_before_the_line_ends():
    found = jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, [[(1.0, 4.2)], []], [clip("a"), clip("b")])
    assert found == [{"after": "SH1", "before": "SH2", "kind": "L", "sec": 1.4}]  # cut at 3.6 s
    # The listener's own line starting at 0.8 s must not be talked over.
    found = jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, [[(1.0, 4.2)], [(0.8, 2.0)]], [clip("a"), clip("b")])
    assert found[0]["sec"] == 0.7


def test_a_j_cut_starts_the_next_speaker_under_the_shot_before_without_two_voices_at_once():
    kinds = {"SH2": "shot_reverse_shot"}
    assert jl.plan_overlaps(SHOTS, kinds, [[(0.5, 2.0)], [(0.6, 3.0)]], [clip("a"), clip("b")]) == [
        {"after": "SH1", "before": "SH2", "kind": "J", "sec": 1.0}
    ]
    assert jl.plan_overlaps(SHOTS, kinds, [[(0.5, 4.5)], [(0.6, 3.0)]], [clip("a"), clip("b")])[0]["sec"] == 0.5
    assert jl.plan_overlaps(SHOTS, kinds, [[(0.5, 4.9)], [(0.6, 3.0)]], [clip("a"), clip("b")]) == []


def test_pd_edits_speed_changes_missing_audio_and_plain_cuts_are_left_alone():
    lines = [[(1.0, 4.2)], []]
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a", trim_out=4.5), clip("b")]) == []
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a", playback_rate=1.5), clip("b")]) == []
    silent = video_cut.CutClip(path="b", source_duration=5.0, has_audio=False)
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a"), silent]) == []
    assert jl.plan_overlaps(SHOTS, {"SH2": "cut_in"}, lines, [clip("a"), clip("b")]) == []


def test_applying_trims_the_picture_and_lays_the_cut_audio_across_the_boundary():
    clips = [clip("a"), clip("b"), clip("c")]
    overlaps = [
        {"after": "SH1", "before": "SH2", "kind": "L", "sec": 1.4},
        {"after": "SH2", "before": "SH3", "kind": "J", "sec": 1.0},
    ]
    out, layers = jl.apply_overlaps(clips, ["SH1", "SH2", "SH3"], overlaps)
    assert (out[0].trim_out, out[2].trim_in) == (3.6, 1.0)
    l_layer, j_layer = layers
    assert (l_layer.path, l_layer.start, l_layer.length, l_layer.source_start) == ("a", 3.6, 1.4, 3.6)
    assert (j_layer.path, j_layer.start, j_layer.length, j_layer.source_start) == ("c", 7.6, 1.0, 0.0)
    graph = video_cut.sound_mix_args("cut.mp4", [l_layer], "out.mp4")
    assert "atrim=3.600:5.000" in graph[graph.index("-filter_complex") + 1]


@pytest.mark.asyncio
async def test_the_cut_makes_the_overlaps_and_mixes_them_only_with_the_gate(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    graph = with_kinds(staging_reply("SC1", ("SH1", "SH2")), "establishing", "reaction")

    async def get_direction(*ids):
        return doc_for(graph)

    cut_env.runs.get_direction = get_direction
    for c in cut_env.runs.clips:
        if c["shotId"] == "SH1":
            c["dialogueTiming"] = [{"beatId": "B1", "startSec": 0.5, "endSec": 4.0}]
    settings = cut_handler.get_settings()
    for gate in ("rc3_jl_cuts_enabled", "rc3_transitions_enabled", "rc3_scene_graph_enabled"):
        monkeypatch.setattr(settings, gate, True)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")]))

    await cut_handler.process_rc3_cut("cut-1234567890")
    cut = cut_env.runs.cut()
    assert cut["status"] == "completed"
    (overlap,) = cut["jlCuts"]["overlaps"]
    assert (overlap["kind"], overlap["after"]) == ("L", "SH1") and cut["jlCuts"]["mixed"] is True
    assert "loudnorm" in cut_env.ffmpeg_args[cut_env.ffmpeg_args.index("-filter_complex") + 1]
    assert "soundBed" not in cut  # the sound bed gate is off

    monkeypatch.setattr(settings, "rc3_jl_cuts_enabled", False)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert "jlCuts" not in cut_env.runs.cut()


# --- captions carried across (the J/L follow-up) --------------------------------------------

Cue = video_cut.CaptionCue


def test_an_l_cut_carries_the_end_of_the_line_onto_the_listener_and_the_caption_runs_on():
    speaker = clip("a", cues=[Cue(1.0, 4.2, "Run, now!")])
    clips, _ = jl.apply_overlaps([speaker, clip("b")], SHOTS, [{"after": "SH1", "before": "SH2", "kind": "L", "sec": 1.4}])
    assert clips[1].cues == [Cue(0.0, 0.6, "Run, now!")]
    # On the cut's timeline: A shows it from 1.0 to 3.6 s, B (from 3.6 s) until 4.2 s.
    a_win = video_cut.map_cue_windows(clips[0].cues, 0.0, 3.6, 1.0)
    b_win = video_cut.map_cue_windows(clips[1].cues, 0.0, 5.0, 1.0)
    assert [(w.start_sec, w.end_sec) for w in a_win] == [(1.0, 3.6)]
    assert [(3.6 + w.start_sec, 3.6 + w.end_sec) for w in b_win] == [(3.6, 4.2)]

    trimmed_listener = clip("b", trim_in=0.5, cues=[Cue(2.0, 3.0, "Who?")])
    overlap = {"after": "SH1", "before": "SH2", "kind": "L", "sec": 1.4}
    clips, _ = jl.apply_overlaps([speaker, trimmed_listener], SHOTS, [overlap])
    assert clips[1].cues == [Cue(0.5, 1.1, "Run, now!"), Cue(2.0, 3.0, "Who?")]
    assert overlap["captionCarried"] is True


def test_a_j_cut_carries_the_start_of_the_next_line_onto_the_end_of_the_shot_before():
    nxt = clip("b", cues=[Cue(0.6, 3.0, "Wait for me")])
    clips, _ = jl.apply_overlaps([clip("a"), nxt], SHOTS, [{"after": "SH1", "before": "SH2", "kind": "J", "sec": 1.0}])
    assert clips[0].cues == [Cue(4.6, 5.0, "Wait for me")]
    assert [(w.start_sec, w.end_sec) for w in video_cut.map_cue_windows(clips[1].cues, 1.0, 5.0, 1.0)] == [(0.0, 2.0)]


def test_a_whole_clip_caption_is_never_replaced_by_a_carried_cue():
    listener = clip("b", caption="(silence)")
    overlap = {"after": "SH1", "before": "SH2", "kind": "L", "sec": 1.4}
    clips, _ = jl.apply_overlaps([clip("a", cues=[Cue(1.0, 4.2, "Run!")]), listener], SHOTS, [overlap])
    assert clips[1].cues == [] and clips[1].caption == "(silence)" and overlap["captionCarried"] is False

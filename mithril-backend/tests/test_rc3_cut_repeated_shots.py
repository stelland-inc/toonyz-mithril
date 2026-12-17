"""Final-cut timeline fix (2026-12-18): one shot in the cut more than once.

The Step 7 timeline can split a clip in two and copy a clip. Before this fix the page dropped those
entries from the export, because the cut took each shot once. Now a shot may repeat, each entry with
its own trim and always the same draw, and the pure logic the cut worker uses reads entries by
position, never by shot id alone.
"""

import os

import pytest

from app.core import rc3_export_check as ec
from app.core import rc3_jl_cuts as jl
from app.core import rc3_sound_plan, video_cut
from app.prompts.rc3 import contracts
from app.workers.handlers import rc3_cut_generation as handler
from tests.test_audio_v7 import DIRECTION, DOC
from tests.test_rc3_cut_handler import env, item, make_job  # noqa: F401  (fixture)


def clip(path="x.mp4", duration=5.0, **edits):
    return video_cut.CutClip(path=path, source_duration=duration, has_audio=True, **edits)


# --- dips ---------------------------------------------------------------------------------


def test_a_dip_enters_a_shot_once_never_between_its_split_halves():
    clips = [clip(), clip(trim_out=2.0), clip(trim_in=2.0)]

    out = video_cut.with_dips(clips, ["SH1", "SH2", "SH2"], {"SH2"})

    assert [(c.fade_in, c.fade_out) for c in out] == [
        (None, video_cut.DIP_SEC), (video_cut.DIP_SEC, None), (None, None),
    ]


def test_a_copy_after_another_shot_is_entered_through_the_dip_again():
    out = video_cut.with_dips([clip(), clip(), clip()], ["SH2", "SH1", "SH2"], {"SH2"})

    assert out[2].fade_in == video_cut.DIP_SEC and out[1].fade_out == video_cut.DIP_SEC


# --- J and L cuts -------------------------------------------------------------------------


def test_two_entries_of_one_shot_are_not_a_dialogue_boundary():
    lines = [[(1.0, 4.2)], [(1.0, 4.2)]]
    assert jl.plan_overlaps(["SH2", "SH2"], {"SH2": "reaction"}, lines, [clip(), clip()]) == []


def test_each_overlap_is_found_at_its_own_boundary_when_a_shot_repeats():
    shot_ids = ["SH1", "SH2", "SH1", "SH2"]
    overlaps = [
        {"after": "SH1", "before": "SH2", "kind": "J", "sec": 0.5},
        {"after": "SH1", "before": "SH2", "kind": "J", "sec": 0.7},
    ]
    assert jl.overlap_positions(shot_ids, overlaps) == [0, 2]


def test_apply_overlaps_trims_the_right_entry_of_a_repeated_shot():
    shot_ids = ["SH1", "SH2", "SH3", "SH2"]
    overlap = {"after": "SH3", "before": "SH2", "kind": "J", "sec": 0.6}

    out, layers = jl.apply_overlaps([clip("a"), clip("b"), clip("c"), clip("d")], shot_ids, [overlap])

    # The second SH2 entry (index 3) is trimmed, not the first one (index 1).
    assert [c.trim_in for c in out] == [None, None, None, 0.6]
    assert len(layers) == 1 and layers[0].path == "d" and layers[0].start == pytest.approx(15.0 - 0.6)


# --- the export check -----------------------------------------------------------------------


def _script(*dialogue_beats):
    beats = [{"beat_id": b, "kind": "dialogue", "text": "대사"} for b in dialogue_beats]
    return {"scenes": [{"scene_id": "S1", "beats": beats}]}


def _manifest(shot_ids, cut_clips, timings, script, beat_shots, total):
    return ec.manifest(
        script=script, script_hash=contracts.digest(script), shot_ids=shot_ids, cut_clips=cut_clips,
        timings=timings, beat_shots=beat_shots, clip_audio={s: "voice" for s in shot_ids},
        span_volumes={b: -20.0 for b in beat_shots}, measured={"durationSec": total, "hasAudio": True},
        target_sec=total, audio_mode=None,
    )


def test_a_line_a_split_cuts_in_two_is_one_whole_placement():
    line = [{"beatId": "B1", "startSec": 1.0, "endSec": 4.0}]
    halves = [clip(trim_in=0.0, trim_out=2.5), clip(trim_in=2.5, trim_out=5.0)]

    t, _, _, placements = ec.timeline(["SH1", "SH1"], halves, [line, line], None)

    assert t["dialogue"] == [{"beat_id": "B1", "start_frame": 24, "end_frame": 96}]
    assert [(p.beat_id, p.start_sec, p.end_sec, p.truncated) for p in placements] == [("B1", 1.0, 4.0, False)]
    m = _manifest(["SH1", "SH1"], halves, [line, line], _script("B1"), {"B1": "SH1"}, 5.0)
    assert m["verdict"] == "pass" and m["codes"] == []


def test_a_split_whose_halves_are_apart_places_each_visible_part():
    line = [{"beatId": "B1", "startSec": 1.0, "endSec": 4.0}]
    other: list[dict] = []
    clips = [clip(trim_in=0.0, trim_out=2.5), clip(), clip(trim_in=2.5, trim_out=5.0)]

    _, _, _, placements = ec.timeline(["SH1", "SH2", "SH1"], clips, [line, other, line], None)

    assert [(p.start_sec, p.end_sec, p.truncated) for p in placements] == [(1.0, 2.5, True), (7.5, 9.0, True)]


def test_a_copy_plays_its_line_again_and_records_the_order_without_blocking():
    line = [{"beatId": "B1", "startSec": 1.0, "endSec": 4.0}]

    m = _manifest(["SH1", "SH1"], [clip(), clip()], [line, line], _script("B1"), {"B1": "SH1"}, 10.0)

    assert "FINAL_DIALOGUE_ORDER" in m["checkFinal"] and m["blocking"] == [] and m["verdict"] == "pass"


# --- the sound plan ---------------------------------------------------------------------------


def test_a_breath_is_laid_at_the_start_of_a_shot_not_again_after_its_split():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, DOC["sceneGraphs"])

    whole = rc3_sound_plan.segments(plan, ["SH1", "SH2"], [5.0, 4.0], {}, [0.0, 0.0], [1.0, 1.0])
    split = rc3_sound_plan.segments(plan, ["SH1", "SH2", "SH2"], [5.0, 2.0, 2.0], {}, [0.0, 0.0, 2.0], [1.0] * 3)

    breaths = lambda laid: [(v["entity_id"], v["start"]) for v in laid["vocal"] if v["kind"] == "breath"]  # noqa: E731
    assert breaths(whole) == [("C_B", 5.4)] and breaths(split) == [("C_B", 5.4)]


# --- the worker -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_cut_renders_every_entry_with_its_own_trim_and_downloads_each_draw_once(env):  # noqa: F811
    env.install(make_job([
        item("SH1", trim_in=0.0, trim_out=2.0),
        item("SH2"),
        item("SH1", trim_in=2.0, trim_out=5.0),
        item("SH1", trim_in=1.0, trim_out=3.0),
    ]))

    result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed"
    assert env.downloads == ["k/SH1-new.mp4", "k/SH2-new.mp4"]
    render_args = env.ffmpeg_runs[0][0]
    inputs = [(render_args[i + 1], render_args[i + 3], render_args[i + 5])
              for i, a in enumerate(render_args) if a == "-ss"]
    assert [(os.path.basename(path), ss, t) for ss, t, path in inputs] == [
        ("clip_0.mp4", "0.000", "2.000"), ("clip_1.mp4", "0.000", "5.000"), ("clip_0.mp4", "2.000", "3.000"),
        ("clip_0.mp4", "1.000", "2.000"),
    ]
    cut = env.runs.cut()
    assert cut["leftOut"] == ["SH3"] and cut["durationSec"] == 12.0


"""Steps 6-7 audit, 2026-12-19, how the clips of the cut meet: the sound at a cut (gap 5), two scenes (gap 9) and the
joins that should look like one picture (gap 11). Offline, $0; with ffmpeg installed the graphs run for real."""

from __future__ import annotations

import copy
import re
import shutil
import subprocess
from dataclasses import replace

import pytest

from app.core import clip_checks, rc3_sound_plan, video_cut
from app.core import rc4_cut_joins as joins
from app.workers.handlers import rc3_cut_generation as handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_cut_handler import env  # noqa: F401
from tests.test_rc3_sound import DIRECTION, doc, graphs

CLIP = video_cut.CutClip("a.mp4", 5.0, True)


def _audio(clip, seconds=5.0):
    plan = video_cut.build_cut_plan([clip], "o.mp4", video_cut.normalize_options(None), font_path="f.ttf")
    graph = plan.args[plan.args.index("-filter_complex") + 1]
    return next(c for c in graph.split(";") if c.endswith("[a0]"))


# --- gap 5: the sound at a cut ----------------------------------------------------------------------------------------


def test_every_join_fades_but_the_film_s_ends_and_the_ones_that_carry_a_line():
    clips = [replace(CLIP, path=f"{i}.mp4") for i in range(4)]
    shots = ["A", "B", "C", "D"]
    out = joins.with_edge_fades(clips, shots, [{"after": "B", "before": "C", "kind": "L", "sec": 0.5}])
    assert [(c.edge_fade_in, c.edge_fade_out) for c in out] == [(0, 0.08), (0.08, 0), (0, 0.08), (0.08, 0)]
    # One clip split in two goes straight on: no fade inside it. A copy of it does not.
    halves = [replace(CLIP, trim_out=2.0), replace(CLIP, trim_in=2.0), replace(CLIP, trim_in=0.0)]
    out = joins.with_edge_fades(halves, ["A", "A", "A"], [])
    assert [(c.edge_fade_in, c.edge_fade_out) for c in out] == [(0, 0), (0, 0.08), (0.08, 0)]


def test_the_sound_fades_and_the_picture_does_not():
    plain = video_cut.build_cut_plan([CLIP], "o.mp4", video_cut.normalize_options(None), font_path="f.ttf").args
    faded = video_cut.build_cut_plan([replace(CLIP, edge_fade_in=0.08, edge_fade_out=0.08)], "o.mp4",
                                     video_cut.normalize_options(None), font_path="f.ttf").args
    assert "".join(faded).replace(",afade=t=in:st=0:d=0.080,afade=t=out:st=4.920:d=0.080", "") == "".join(plain)
    # A fade the person set, or a dip, is already there.
    assert _audio(replace(CLIP, fade_in=0.3, edge_fade_in=0.08)).count("afade") == 1


def test_the_voices_come_to_one_level_and_a_quiet_room_is_not_raised():
    levels = [-30.0, -20.0, -18.0, -12.0, -40.0, None]
    speaks = [True, True, True, False, False, True]
    assert joins.gains_db(levels, speaks) == [6.0, 0.0, -2.0, -6.0, 0.0, 0.0]
    assert joins.gains_db([-20.0, None], [False, False]) == [0.0, 0.0]
    clips = [CLIP, replace(CLIP, volume=0.5), replace(CLIP, volume=0), CLIP]
    out = joins.with_levels(clips, [6.0, 6.0, 6.0, 0.0])
    assert [c.volume for c in out] == [1.9953, 0.9976, 0, None] and out[3] is CLIP


def test_the_clips_own_background_steps_back_outside_its_lines():
    clip = joins.with_low_background(replace(CLIP, trim_in=1.0, playback_rate=2.0), [(0.0, 0.5), (2.0, 3.0)])
    assert clip.speech == [(0.5, 1.0)]  # in the cut's own seconds; the line trimmed away is gone
    assert "volume='0.600+0.400*clip(min((t-0.350)/0.15,(1.150-t)/0.15),0,1)':eval=frame" in _audio(clip)
    assert ",volume=0.600[a0]" in _audio(joins.with_low_background(CLIP, []))
    assert _audio(CLIP) == _audio(replace(CLIP, speech=[(1.0, 2.0)]))  # its own level: nothing added


# --- gap 9: two scenes ------------------------------------------------------------------------------------------------

SHOTS = ["SH1", "SH2", "SH3", "SH4", "SH5"]


def _script(*refs, times=("", "", "")):
    return {"scenes": [{"scene_id": f"SC{i}", "location_ref": ref, "time_context": time}
                       for i, (ref, time) in enumerate(zip(refs, times, strict=True), start=1)]}


def _doc(**kinds):
    out = {**doc(), "sceneGraphs": copy.deepcopy(graphs())}
    for entry in out["sceneGraphs"].values():
        for shot in entry["graph"]["scene"]["shots"]:
            shot["transition_in"] = {"kind": kinds.get(shot["shot_id"], "cut_in"), "reason": "t"}
    return out


def test_two_scenes_meet_by_where_and_when_they_play():
    """SC1 and SC2 play in the alley at night, SC3 there at dawn (tests.test_rc3_sound.graphs)."""
    same = _script("L1", "L1", "L1")
    assert joins.scene_dips(SHOTS, _doc(), same) == {4: 0.3}                          # another time
    assert joins.scene_dips(SHOTS, _doc(SH3="scene_change"), same) == {4: 0.3}        # the label alone makes no dip
    assert joins.scene_dips(SHOTS, _doc(SH3="establishing"), _script("L1", "L2", "L2")) == {2: 0.3, 4: 0.3}
    assert joins.scene_dips(SHOTS, _doc(), None) == {4: 0.3}                          # no script: staging's own places
    assert joins.scene_dips(SHOTS, _doc(SH2="time_skip"), same) == {1: 0.3, 4: 0.3}   # a skip inside a scene
    assert joins.scene_dips(["SH1", "SH1", "SH5"], _doc(), same) == {2: 0.3}


def test_entering_and_leaving_a_dream_takes_longer():
    assert joins.scene_dips(SHOTS, _doc(SH3="dream_enter"), _script("L1", "L1", "L1"))[2] == 0.6
    dream = _script("L1", "L1", "L1", times=("", "나린의 꿈", ""))
    assert joins.scene_dips(SHOTS, _doc(), dream) == {2: 0.6, 4: 0.6}
    assert joins.scene_dips(SHOTS, _doc(), _script("L1", "L1", "L1"), {"SC2": "flashback"}) == {2: 0.3, 4: 0.3}


def test_a_dip_keeps_the_fade_the_person_set():
    clips = [CLIP, replace(CLIP, fade_in=1.0), CLIP]
    out = joins.with_scene_dips(clips, {1: 0.6, 2: 0.3})
    assert [(c.fade_in, c.fade_out) for c in out] == [(None, 0.6), (1.0, 0.3), (0.3, None)]


def test_one_scenes_sound_crosses_over_into_the_next():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, graphs())
    beds = rc3_sound_plan.segments(plan, SHOTS, [2.0] * 5)["beds"]
    assert [(b["start"], b["length"]) for b in beds] == [(0.0, 8.0), (8.0, 2.0)]
    crossed = rc3_sound_plan.segments(plan, SHOTS, [2.0] * 5, bed_lead=0.5)["beds"]
    assert [(b["start"], b["length"]) for b in crossed] == [(0.0, 8.5), (7.5, 2.5)]


# --- gap 11: joins that should look like one picture ------------------------------------------------------------------


def test_only_a_shot_that_goes_straight_on_is_compared():
    document = _doc(SH2="continuous", SH4="continuous", SH3="continuous")
    assert joins.seams(["SH1", "SH2", "SH3", "SH4"], document) == [0, 2]  # SH3 opens its scene
    assert joins.seams(["SH2", "SH1", "SH4"], document) == []


# --- the cut ----------------------------------------------------------------------------------------------------------

SWITCHES = ("rc4_cut_audio_joins_enabled", "rc4_scene_joins_enabled")


async def _cut(env, monkeypatch, *on, similarity="0.31"):  # noqa: F811
    for name in ("rc3_transitions_enabled", "rc3_scene_graph_enabled", "rc3_sound_bed_enabled", "rc3_clip_checks_enabled",
                 *on):
        monkeypatch.setattr(handler.get_settings(), name, True)
    document = _doc(SH2="continuous")

    async def get_direction(*ids):
        return document

    async def get_run(*ids):
        return {"script": _script("L1", "L2", "L2")}

    env.runs.get_direction, env.runs.get_run = get_direction, get_run
    env.runs.clips[0].update({"audioSource": "native", "dialogueTiming": [{"startSec": 1.0, "endSec": 2.0}]})
    env.runs.clips[1].update({"audioSource": "native"})
    env.runs.clips[2].update({"audioSource": "native", "spokenLine": "C_A\thi"})  # it speaks, nobody knows when
    levels = iter((-26.0, -15.0, -20.0))
    env.compared, env.sound = [], {}

    async def measured(path):
        return {"lufs": next(levels)}

    async def stderr(args):
        env.compared.append(args)
        return f"SSIM Y:{similarity} All:{similarity} (1.0)"

    async def lay_sound(**kwargs):
        env.sound.update(kwargs)
        return [], {}

    monkeypatch.setattr(handler.rc3_audio_qa, "run_measure", measured)
    monkeypatch.setattr(handler, "_ffmpeg_stderr", stderr)
    monkeypatch.setattr(handler.rc3_sound, "lay_sound", lay_sound)
    env.install(cut_tests.make_job([cut_tests.item(s) for s in cut_tests.SHOTS]))
    result = await handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "completed", result
    args = env.ffmpeg_runs[0][0]
    chains = args[args.index("-filter_complex") + 1].split(";")
    return env.runs.cut(), [next(c for c in chains if c.endswith(f"[a{i}]")) for i in range(3)], chains


@pytest.mark.asyncio
async def test_the_cut_joins_its_sound(env, monkeypatch):  # noqa: F811
    cut, sound, _ = await _cut(env, monkeypatch, "rc4_cut_audio_joins_enabled")
    assert [(x["shotId"], x["gainDb"]) for x in cut["audioLevels"]] == [("SH1", 3.0), ("SH2", -6.0), ("SH3", -3.0)]
    assert "0.600+0.400*" in sound[0] and "volume=1.413" in sound[0] and "volume=0.600,volume=0.501" in sound[1]
    assert sound[2].count("volume") == 1 and "volume=0.708" in sound[2]  # levelled, but its voice never steps back
    assert [len(re.findall("afade=t=in:st=0:d=0.080", s)) for s in sound] == [0, 1, 1]
    assert [len(re.findall("afade=t=out:st=4.920:d=0.080", s)) for s in sound] == [1, 1, 0]
    assert "bed_lead" not in env.sound


@pytest.mark.asyncio
async def test_the_cut_dips_between_places_and_crosses_the_scene_sounds(env, monkeypatch):  # noqa: F811
    cut, _, chains = await _cut(env, monkeypatch, "rc4_scene_joins_enabled")
    assert cut["sceneJoins"] == [{"after": "SH2", "before": "SH3", "dipSec": 0.3}]
    video = [c for c in chains if re.search(r"\[v\d\]$", c)]
    assert ["fade=" in c for c in video] == [False, True, True] and env.sound["bed_lead"] == 0.5


@pytest.mark.asyncio
async def test_a_weak_join_is_named_and_never_stops_the_cut(env, monkeypatch):  # noqa: F811
    cut, _, _ = await _cut(env, monkeypatch)
    assert cut["seams"] == [{"after": "SH1", "before": "SH2", "kind": "continuous", "similarity": 0.31, "weak": True}]
    assert env.compared[0][:6] == ["-hide_banner", "-nostats", "-ss", "4.900", "-i", env.compared[0][5]]

    async def broken(args):
        raise RuntimeError("no ffmpeg")

    monkeypatch.setattr(handler, "_ffmpeg_stderr", broken)
    out = await handler._seams(env.runs, ("p", "r", "d"), [{"shot_id": "SH1"}, {"shot_id": "SH2"}], [CLIP, CLIP])
    assert out[0]["similarity"] is None and out[0]["weak"] is False


@pytest.mark.asyncio
async def test_with_both_switches_off_the_cut_is_as_before(env, monkeypatch):  # noqa: F811
    cut, sound, _ = await _cut(env, monkeypatch)
    assert "audioLevels" not in cut and "sceneJoins" not in cut and "bed_lead" not in env.sound
    assert all("volume" not in s and "afade" not in s for s in sound)


# --- with ffmpeg ------------------------------------------------------------------------------------------------------


def _ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-y", *args], check=True, capture_output=True, text=True).stderr


def _volume(path, start, length):
    log = _ffmpeg("-ss", str(start), "-t", str(length), "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-")
    return float(re.search(r"max_volume: (-?[\d.]+) dB", log).group(1))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_the_joins_sound_right_for_real(tmp_path):
    clips = []
    for name, colour, volume in (("a", "red", 0.5), ("b", "blue", 0.1)):
        path = str(tmp_path / f"{name}.mp4")
        _ffmpeg("-f", "lavfi", "-i", f"testsrc=size=320x180:rate=24:duration=2,drawbox=color={colour}:t=fill:w=160",
                "-f", "lavfi", "-i", f"sine=frequency=440:duration=2,volume={volume}", "-ac", "2", "-shortest", path)
        clips.append(video_cut.CutClip(path, 2.0, True))
    plain = [joins.with_low_background(clips[0], [(0.5, 1.0)]), clips[1]]
    out = str(tmp_path / "o.mp4")
    made = joins.with_edge_fades(joins.with_levels(plain, [0.0, 6.0]), ["A", "B"], [])
    _ffmpeg(*video_cut.build_cut_plan(made, out, video_cut.normalize_options(None), font_path="f.ttf",
                                      captions_enabled=False).args[1:])
    said, beside = _volume(out, 0.6, 0.3), _volume(out, 1.4, 0.3)
    assert 3.4 < said - beside < 5.4                                # its background steps back outside the line
    assert _volume(out, 1.985, 0.03) < beside - 6                   # nearly silent at the cut itself
    assert abs(_volume(out, 2.5, 0.5) - _volume(clips[1].path, 0.5, 0.5) - 6) < 1

    same = clip_checks.parse_similarity(_ffmpeg(*clip_checks.seam_args(clips[0].path, 1.9, clips[0].path, 1.9)))
    other = clip_checks.parse_similarity(_ffmpeg(*clip_checks.seam_args(clips[0].path, 1.9, clips[1].path, 0.0)))
    assert same > 0.98 > other

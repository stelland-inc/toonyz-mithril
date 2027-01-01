"""The last mix of a cut (``app/core/rc4_final_mix.py``, ``rc4_final_mix_enabled``; owner, 2026-12-31)."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import replace

import pytest

import tests.test_rc3_cut_handler as cut_tests
from app.core import rc4_final_mix as mix
from app.core import video_cut
from app.workers.handlers import rc3_cut_generation as handler
from tests.test_rc3_cut_handler import env  # noqa: F401

T = -16.0


def rows(*parts):
    """``(until second, LUFS)`` as ffmpeg would list it, ten times a second."""
    out, at = [], 0.0
    for until, level in parts:
        while at < until - 1e-6:
            at = round(at + 0.1, 1)
            out.append((at, level))
    return out


def heard(parts, lines, kept=None):
    return mix.Heard(rows(*parts), kept or (0.0, parts[-1][0]), lines)


# --- measuring --------------------------------------------------------------------------------------------------------


def test_the_levels_are_read_from_ffmpeg_s_own_words():
    said = ("[Parsed_ebur128_0 @ 0x1] t: 0.0999792  TARGET:-23 LUFS    M:-120.7 S:-120.7     I: -70.0 LUFS       LRA:   0.0 LU\n"
            "[Parsed_ebur128_0 @ 0x1] t: 0.5        TARGET:-23 LUFS    M: -14.2 S:-120.7     I: -14.2 LUFS       LRA:   0.0 LU\n"
            "[Parsed_ebur128_0 @ 0x1] t: 0.6        TARGET:-23 LUFS    M:  -inf S:-120.7     I: -14.2 LUFS       LRA:   0.0 LU\n")
    assert mix.parse_rows(said) == [(0.0999792, -120.7), (0.5, -14.2)]


def test_a_line_is_measured_where_it_is_spoken_and_a_pause_in_it_does_not_count():
    r = rows((2, -40), (3, -12), (4, -60), (5, -12), (9, -30))
    assert mix.loudness(r, [(2.0, 5.0)]) == pytest.approx(-12, abs=0.6)
    assert mix.loudness(r, [(6.0, 9.0)]) == -30 and mix.loudness(rows((3, -120)), None) is None


# --- the voices -------------------------------------------------------------------------------------------------------


def test_the_lines_come_together_and_a_shout_is_still_a_shout():
    levels = [-10.0, -16.0, -20.0, -28.0]
    after = [x + g for x, g in zip(levels, mix.line_gains(levels, T), strict=True)]
    assert after == sorted(after, reverse=True) and max(after) - min(after) <= 2 * mix.KEEP_MAX  # 18 LU apart before
    assert all(abs(x - T) <= mix.KEEP_MAX for x in after)
    assert mix.line_gains([-14.0, -14.0], T) == [-2.0, -2.0] and mix.line_gains([None, -60.0], T) == [0.0, 0.0]


def test_a_quiet_line_is_raised_only_so_far():
    assert mix.line_gains([-40.0, -40.0], T) == [mix.LINE_GAIN_MAX] * 2


def test_two_lines_of_one_clip_each_get_their_own_gain_and_the_place_between_is_not_raised():
    clip = heard([(1, -40), (3, -10), (5, -40), (8, -22), (10, -40)], [(1.0, 3.0), (5.0, 8.0)])
    (steps,), (said,) = mix.clip_steps([clip], T)
    first, second = (x["gainDb"] for x in said)
    assert first < 0 < second
    assert mix.gain_at(steps, 2.0) == first and mix.gain_at(steps, 6.5) == second
    assert mix.gain_at(steps, 4.0) == first and mix.gain_at(steps, 9.5) == second


def test_what_is_louder_than_the_voices_between_two_lines_steps_back_but_only_so_far():
    clip = heard([(3, -16), (6, -12), (9, -16)], [(0.0, 3.0), (6.0, 9.0)])
    (steps,), (said,) = mix.clip_steps([clip], T)
    assert mix.gain_at(steps, 4.5) == pytest.approx(said[0]["gainDb"] - mix.BETWEEN_MOST)  # a line off its time is still heard


def test_a_clip_nobody_speaks_in_is_only_turned_down():
    loud, quiet, unknown = heard([(4, -8)], []), heard([(4, -50)], []), None
    steps, said = mix.clip_steps([loud, quiet, unknown], T)
    assert steps == [[(0.0, T + mix.WORDLESS + 8)], [(0.0, 0.0)], []] and said == [[], [], []]


def test_a_line_the_cut_leaves_out_is_not_measured():
    clip = heard([(3, -5), (6, -16)], [(0.0, 3.0), (4.0, 6.0)], kept=(3.5, 6.0))
    _, (said,) = mix.clip_steps([clip], T)
    assert [x["startSec"] for x in said] == [4.0] and said[0]["gainDb"] == 0.0


def test_a_line_carried_over_a_cut_keeps_its_gain():
    clip = video_cut.CutClip("/t/a.mp4", 8.0, True, level_steps=[(0.0, -6.0), (4.0, 6.0)])
    (layer,) = mix.carried([video_cut.SoundLayer("/t/a.mp4", 5.0, 1.0, 1.0, source_start=5.0)], [clip])
    assert layer.kind == "line" and layer.volume == pytest.approx(mix.db(6.0), abs=1e-3)
    # A line that begins late in what is laid is not as soft as the room before it.
    two = mix.carried([video_cut.SoundLayer("/t/a.mp4", 2.0, 1.4, 1.0, source_start=3.2)], [clip])
    assert [(x.start, x.length, x.source_start) for x in two] == [(2.0, 0.8, 3.2), (2.8, 0.6, 4.0)]
    assert [x.volume for x in two] == [pytest.approx(mix.db(g), abs=1e-3) for g in (-6.0, 6.0)]
    late = replace(clip, level_steps=[(0.0, -6.0), (2.0, 4.0), (3.4, -6.0)])
    cut_in = mix.carried([video_cut.SoundLayer("/t/a.mp4", 0.0, 3.0, 1.0, source_start=1.97)], [late])
    assert [(x.start, round(x.volume, 2)) for x in cut_in] == [(0.0, round(mix.db(4.0), 2)), (1.43, round(mix.db(-6.0), 2))]


def test_a_line_inside_another_does_not_end_it():
    (steps,), said = mix.clip_steps([heard([(6, -20), (8, -40)], [(1.0, 6.0), (2.0, 3.0)])], T)
    assert len(said) == 1 and not any(3.0 < at < 5.9 for at, _ in steps)


# --- the music, the place, the effects ----------------------------------------------------------------------------------


@pytest.mark.parametrize("level", [-40.0, -27.0, -16.0, -8.0])
def test_the_music_lies_as_far_under_the_voices_whatever_its_file_measures(level):
    steps = mix.music_steps(rows((30, level)), (0.0, 30.0), 0.0, T, [(10.0, 14.0)], [], [])
    heard_at = [round(level + mix.gain_at(steps, s), 1) for s in (5, 12, 20)]
    wanted = [T + mix.OPEN, T + mix.UNDER, T + mix.OPEN]
    assert heard_at == (wanted if level > -35 else [-28.0, -28.0 - 1, -28.0])  # no more than LAYER_GAIN_MAX louder


def _at(expression, t):
    """What ffmpeg makes of a gain expression at ``t``."""
    return eval(expression, {"clip": lambda x, a, b: max(a, min(b, x)), "min": min, "max": max, "t": t})  # noqa: S307


def test_a_whisper_has_more_room_than_a_shout():
    def lies(played):
        steps = mix.music_steps(rows((30, -20)), (0.0, 30.0), 0.0, T, [(10.0, 14.0, *played)], [], [])
        return -20 + mix.gain_at(steps, 12) - T

    assert [round(lies(p), 1) for p in ((-3.0,), (0.0,), (), (3.0,))] == [-20.0, -13.0, -13.0, -9.0]
    assert lies((3.0,)) < mix.OPEN  # even under a shout it steps back


def test_between_two_close_lines_it_lies_as_under_the_softer():
    steps = mix.music_steps(rows((30, -20)), (0.0, 30.0), 0.0, T, [(5.0, 7.0, 3.0), (8.0, 10.0, -3.0), (20.0, 22.0, 3.0)], [], [])
    assert [round(-20 + mix.gain_at(steps, t) - T, 1) for t in (6, 7.4, 9, 12, 21)] == [-9.0, -20.0, -20.0, -7.0, -9.0]


def test_how_a_line_is_played_is_read_from_what_was_measured():
    said = [{"startSec": 1.0, "endSec": 3.0, "lufs": -28.0, "gainDb": 9.0}, {"startSec": 4.0, "endSec": 6.0, "lufs": -10.0, "gainDb": -3.0}]
    assert mix.played(said, (1.1, 2.9), T) == -3.0 and mix.played(said, (3.9, 6.0), T) == 3.0
    assert mix.played(said, (7.0, 8.0), T) == 0.0 == mix.played([{**said[0], "lufs": None}], (1.0, 3.0), T)


def test_the_music_goes_fast_and_comes_back_slowly():
    said = mix.step_expression([(0.0, -4.0), (5.0, -10.0), (8.0, -4.0)], mix.DUCK_RAMP, mix.DUCK_RETURN)
    low, high = mix.db(-10.0), mix.db(-4.0)
    assert _at(said, 5.3) == pytest.approx(low, abs=1e-3) == pytest.approx(_at(said, 7.9), abs=1e-3)
    assert low < _at(said, 8.6) < high - 0.05 and _at(said, 9.5) == pytest.approx(high, abs=1e-3)


def test_a_change_that_has_not_arrived_goes_on_from_where_it_is():
    steps = [(0.0, -4.0), (5.0, -24.0), (8.0, -4.0), (8.5, -24.0), (9.0, -4.0)]
    said = mix.step_expression(steps, mix.DUCK_RAMP, mix.DUCK_RETURN)
    heard = [_at(said, t / 50) for t in range(0, 700)]
    assert min(heard) >= mix.db(-24.0) - 1e-3 and max(heard) <= mix.db(-4.0) + 1e-3
    assert heard[-1] == pytest.approx(mix.db(-4.0), abs=1e-3) and max(abs(a - b) for a, b in zip(heard, heard[1:], strict=False)) < 0.06


def test_a_little_of_the_place_stays_in_a_silence():
    room = video_cut.SoundLayer("/t/p.mp3", 0, 4, 0.3, loop=True, kind="room")
    assert mix.layer_gain(room, rows((10, -30)), T) == T + mix.PLACE + mix.ROOM_TONE + 30


def test_under_a_line_the_music_leaves_the_consonants_free():
    def graph(speech):
        args = mix.mix_args("/t/v.mp4", [mix.Laid(video_cut.SoundLayer("/t/m.mp3", 0, 9, 0.2, music=True), [(0.0, -4.0)], [], speech)], None)
        return args[args.index("-filter_complex") + 1]

    assert mix.CLEAR in graph(((2.0, 4.0),)) and mix.CLEAR not in graph(()) and mix.CLEAR not in graph(((12.0, 14.0),))


def test_the_music_is_back_before_the_line_and_does_not_pump_between_two():
    steps = mix.music_steps(rows((30, -20)), (0.0, 30.0), 0.0, T, [(5.0, 7.0), (7.6, 9.0), (15.0, 16.0)], [], [])
    assert [round(at, 2) for at, _ in steps] == [0.0, 5.0 - mix.DUCK_RAMP, 9.0, 15.0 - mix.DUCK_RAMP, 16.0]


def test_a_calm_section_lies_lower_and_one_the_music_model_made_too_loud_is_brought_back():
    parts = [(0.0, 10.0, mix.SECTION[1]), (10.0, 20.0, 0.0)]
    steps = mix.music_steps(rows((10, -14), (20, -20)), (0.0, 20.0), 0.0, T, [], parts, [])
    assert -14 + mix.gain_at(steps, 5) == pytest.approx(T + mix.OPEN - 3, abs=0.3)
    assert -20 + mix.gain_at(steps, 15) == pytest.approx(T + mix.OPEN, abs=0.3)


def test_the_silences_of_a_section_are_not_measured():
    loud_rest = rows((5, -20), (8, -2), (20, -20))
    (step,) = mix.music_steps(loud_rest, (0.0, 20.0), 0.0, T, [], [], [(5.0, 8.4)])
    assert -20 + step[1] == pytest.approx(T + mix.OPEN, abs=0.3)


def test_a_silence_after_a_section_takes_nothing_from_it():
    steps = mix.music_steps(rows((5, -30), (20, -20)), (0.0, 10.0), 0.0, T, [], [], [(12.0, 15.0)])
    assert steps == mix.music_steps(rows((5, -30), (20, -20)), (0.0, 10.0), 0.0, T, [], [], [])
    assert mix.music_steps(rows((5, -30)), (0.0, 5.0), 0.0, T, [], [], [(5.0, 9.0)])


def test_the_story_s_sections_say_how_far_under():
    told = [{"start": 4.0, "parts": [{"start": 0.0, "length": 6.0, "tension": 1}, {"start": 6.0, "length": 2.0, "rest": True},
                                     {"start": 8.0, "length": 5.0, "tension": 5}, {"start": 13.0, "length": 5.0, "dynamics": "faint"}]}]
    assert mix.section_levels(told) == [(4.0, 10.0, -3.0), (12.0, 17.0, 0.0), (17.0, 22.0, mix.FAINT)]
    assert mix.section_levels(None) == []


def test_the_place_and_an_effect_are_laid_by_what_they_measure():
    place = video_cut.SoundLayer("/t/p.mp3", 0, 20, 0.3, loop=True)
    assert mix.layer_gain(place, rows((10, -30)), T) == T + mix.PLACE + 30
    door = video_cut.SoundLayer("/t/d.mp3", 3, 2, 0.7, kind="effect")
    assert mix.layer_gain(door, rows((1, -60), (1.5, -18), (2, -60)), T) == T + mix.EFFECT + 18
    assert mix.layer_gain(door, rows((2, -120)), T) is None


def test_the_film_moves_by_one_gain():
    assert mix.final_gain(-18.0, T) == 2.0 and mix.final_gain(None, T) == 0.0 and mix.final_gain(-90.0, T) == 0.0


# --- the filters ------------------------------------------------------------------------------------------------------


def test_a_clip_with_no_steps_renders_as_before():
    clip = video_cut.CutClip("/t/a.mp4", 5.0, True)
    assert video_cut.level_steps_filter(clip, 0.0, 1.0) == ""


def test_the_steps_follow_the_trim_and_the_speed():
    clip = video_cut.CutClip("/t/a.mp4", 8.0, True, level_steps=[(0.0, 0.0), (1.0, -6.0), (5.0, 6.0)])
    said = video_cut.level_steps_filter(clip, 2.0, 2.0)
    assert said == ",volume='0.5012+1.4941*clip((t-1.500)/0.2,0,1)':eval=frame"  # it begins inside the second stretch


def test_the_whole_is_one_graph_with_no_normaliser_that_rides_the_level():
    args = mix.mix_args("/t/v.mp4", [mix.Laid(video_cut.SoundLayer("/t/p.mp3", 0, 9, 0.2, loop=True), [], [])], "/t/o.mp4",
                        gain_db=2.0)
    graph = args[args.index("-filter_complex") + 1]
    assert "loudnorm" not in graph and "volume=2.00dB" in graph and graph.index("aresample=192000") < graph.index("alimiter")
    assert args[args.index("-c:v") + 1] == "copy" and "-stream_loop" in args
    measured = mix.mix_args("/t/v.mp4", [], None)
    assert "alimiter" not in " ".join(measured) and measured[-2:] == ["null", "-"]


# --- the cut ----------------------------------------------------------------------------------------------------------

SUMMARY = ("[Parsed_ebur128_1 @ 0x1] Summary:\n\n  Integrated loudness:\n    I:         {} LUFS\n    Threshold: -30.0 LUFS\n\n"
           "  Loudness range:\n    LRA:         6.0 LU\n\n  True peak:\n    Peak:       {} dBFS\n")


async def _cut(env, monkeypatch, *, fail=False, on=True, track=False, whole=((-20.0, -2.0), (-17.0, -2.0), (-16.1, -2.0))):  # noqa: F811
    monkeypatch.setattr(handler.get_settings(), "rc4_final_mix_enabled", on)
    env.runs.clips[0].update({"dialogueTiming": [{"startSec": 1.0, "endSec": 2.0}]})
    env.runs.clips[2].update({"spokenLine": "C_A\thi"})  # it speaks, nobody knows when
    levels = {"clip_0.mp4": -26.0, "clip_1.mp4": -8.0, "clip_2.mp4": -10.0, "bed.mp3": -9.0}
    long = {"bed.mp3": 20}
    whole = iter(whole)

    async def measured(path):
        name = path.rsplit("/", 1)[1]
        return rows((long.get(name, 5), levels[name]))

    async def stderr(args):
        if fail:
            raise RuntimeError("no ffmpeg")
        return SUMMARY.format(*next(whole))

    async def probe(path):
        return (20.0 if path.endswith("bed.mp3") else 5.0, True)

    monkeypatch.setattr(handler, "_probe", probe)
    monkeypatch.setattr(handler, "_loudness_rows", measured)
    monkeypatch.setattr(handler, "_ffmpeg_stderr", stderr)
    job = cut_tests.make_job([cut_tests.item(s) for s in cut_tests.SHOTS])
    if track:
        job.rc3_cut_music = {"track_id": "m1", "muted_shot_ids": ["SH2"]}
        env.runs.tracks["m1"] = {"status": "completed", "audioKey": "k/m1.mp3"}
    env.install(job)
    result = await handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "completed", result
    return env.runs.cut(), [a[a.index("-filter_complex") + 1] for a, _ in env.ffmpeg_runs if "-filter_complex" in a]


@pytest.mark.asyncio
async def test_the_cut_levels_each_line_and_ends_at_its_target(env, monkeypatch):  # noqa: F811
    cut, graphs = await _cut(env, monkeypatch)
    said = {x["shotId"]: x for x in cut["audioLevels"]}
    assert said["SH1"]["lines"][0]["gainDb"] == 7.0 and said["SH3"]["gainDb"] == -3.0  # they were 16 LU apart, now 6
    assert said["SH2"] == {"shotId": "SH2", "lufs": None, "gainDb": -11.0, "lines": []}
    assert "eval=frame" in graphs[0] and [("volume=4.00dB" in g, "volume=5.00dB" in g) for g in graphs[1:]] == [(True, False), (False, True)]
    assert cut["loudness"]["lufs"] == -16.1 and cut["loudness"]["target"]["lufs"] == T and cut["loudness"]["error"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("passes", "ceilings"), [
    (((-20.0, -2.0), (-16.1, -0.5), (-16.1, -1.8)), [-1.5, -2.5]),  # over its limit by 1 dB: once more, 1 dB lower
    (((-20.0, -2.0), (-16.1, -0.5), (-16.1, -0.9), (-16.1, -0.7)), [-1.5, -2.5, -3.1]),  # three passes at most
    (((-20.0, -2.0), (-16.1, -1.45)), [-1.5])])
async def test_a_film_whose_peak_the_encoder_put_over_the_limit_is_mixed_again(env, monkeypatch, passes, ceilings):  # noqa: F811
    cut, graphs = await _cut(env, monkeypatch, whole=passes)
    found = [float(g.split("alimiter=limit=")[1].split(":")[0]) for g in graphs if "alimiter" in g]
    assert found == pytest.approx([mix.db(c - mix.PEAK_MARGIN) for c in ceilings], abs=1e-3)
    assert cut["loudness"]["truePeak"] == passes[-1][1]


@pytest.mark.asyncio
async def test_the_cut_lays_its_track_under_the_voices_in_the_same_pass(env, monkeypatch):  # noqa: F811
    cut, graphs = await _cut(env, monkeypatch, track=True)
    assert not env.measure_runs and all("loudnorm" not in g for g in graphs)
    (music,) = cut["loudness"]["layers"]
    # The soft line of the first clip, then all of the loud third, which speaks at a time nobody knows; the muted clip is silent.
    assert music["kind"] == "music" and music["gainDb"] == [T + mix.OPEN + 9, T + mix.under(-3) + 9, T + mix.OPEN + 9, T + mix.under(3) + 9]
    assert "volume='1-" in graphs[1]


@pytest.mark.asyncio
async def test_a_mix_that_fails_leaves_the_older_one(env, monkeypatch):  # noqa: F811
    cut, graphs = await _cut(env, monkeypatch, fail=True, track=True)
    assert "RuntimeError" in cut["loudness"]["error"] and env.measure_runs and "loudnorm" in graphs[-1]


@pytest.mark.asyncio
async def test_off_the_cut_is_as_before(env, monkeypatch):  # noqa: F811
    cut, graphs = await _cut(env, monkeypatch, on=False)
    assert "audioLevels" not in cut and "loudness" not in cut and len(graphs) == 1 and "eval=frame" not in graphs[0]


# --- with ffmpeg ------------------------------------------------------------------------------------------------------


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_a_loud_and_a_soft_track_end_the_same_for_real(tmp_path):
    def run(*args):
        return subprocess.run(["ffmpeg", "-hide_banner", "-y", *args], check=True, capture_output=True, text=True).stderr

    film = str(tmp_path / "v.mp4")
    run("-f", "lavfi", "-i", "color=red:s=64x64:d=12", "-f", "lavfi", "-i", "sine=f=500:d=12", "-af",
        "volume='if(between(t,4,7),1,0.001)':eval=frame", "-c:v", "libx264", "-c:a", "aac", film)
    ends = []
    for name, level in (("soft", 0.3), ("loud", 3.0)):
        track, out = str(tmp_path / f"{name}.wav"), str(tmp_path / f"{name}.mp4")
        run("-f", "lavfi", "-i", "sine=f=300:d=12", "-af", f"volume={level}", track)
        steps = mix.music_steps(mix.parse_rows(run(*mix.measure_args(track)[2:])), (0.0, 12.0), 0.0, T, [(4.0, 7.0)], [], [])
        bed = mix.Laid(video_cut.SoundLayer(track, 0.0, 12.0, 0.5, music=True), steps, [(9.0, 11.0)], ((4.0, 7.0),))
        said = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", run(*mix.mix_args(film, [bed], None)[3:]))[-1])
        run(*mix.mix_args(film, [bed], out, gain_db=mix.final_gain(said, T))[3:])
        r = mix.parse_rows(run(*mix.measure_args(out)[2:]))
        ends.append([mix.loudness(r, [w]) for w in ((1.0, 3.0), (4.5, 6.5))])
        assert (mix.loudest(r, [(9.5, 10.5)]) or -99) < -45  # the silence stays
    assert ends[0] == pytest.approx(ends[1], abs=0.7)

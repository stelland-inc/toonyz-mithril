"""#1017 step 7: the pure ffmpeg builder for the RC3 final cut."""

import pytest

from app.core import video_cut as vc
from app.core.video_cut import CaptionCue, CutClip, CutLimitError


def clip(**kw) -> CutClip:
    base = dict(path="/tmp/a.mp4", source_duration=10.0, has_audio=True)
    base.update(kw)
    return CutClip(**base)


def build(clips, options=None, **kw):
    return vc.build_cut_plan(
        clips, "/tmp/out.mp4", options or vc.ExportOptions(), font_path="font.ttf", **kw
    )


def graph(plan) -> str:
    return plan.args[plan.args.index("-filter_complex") + 1]


# --- options and canvas ---------------------------------------------------------------


def test_options_fall_back_per_field():
    assert vc.normalize_options(None) == vc.ExportOptions()
    got = vc.normalize_options({"format": "avi", "aspect": "9:16", "resolution": "1080"})
    assert (got.format, got.aspect, got.resolution) == ("mp4", "9:16", 1080)
    assert vc.normalize_options({"resolution": 480}).resolution == 720
    assert vc.normalize_options({"resolution": "x"}).resolution == 720


def test_canvas_matches_the_editor_export():
    assert vc.canvas_size("16:9", 720) == (1280, 720)
    assert vc.canvas_size("16:9", 1080) == (1920, 1080)
    assert vc.canvas_size("9:16", 720) == (720, 1280)
    assert vc.canvas_size("1:1", 1080) == (1080, 1080)


# --- clamps (same limits as exportSpec.ts / useTimelinePlayback.ts) -------------------


def test_rate_and_volume_clamps():
    assert vc.clamp_rate(None) == 1 and vc.clamp_rate(9) == 2 and vc.clamp_rate(0.1) == 0.5
    assert vc.clamp_rate(float("nan")) == 1
    assert vc.clamp_volume(None) == 1 and vc.clamp_volume(5) == 2 and vc.clamp_volume(-1) == 0


def test_fade_is_at_most_half_the_clip():
    assert vc.clamp_fade(0.5, 4) == 0.5
    assert vc.clamp_fade(5, 4) == 2
    assert vc.clamp_fade(None, 4) == 0 and vc.clamp_fade(-1, 4) == 0 and vc.clamp_fade(1, 0) == 0


def test_trim_stays_inside_the_source_and_at_least_half_a_second():
    assert vc.clamp_trim(None, None, 10) == (0, 10)
    assert vc.clamp_trim(-3, 99, 10) == (0, 10)
    assert vc.clamp_trim(9.9, 10, 10) == (9.5, 10)
    assert vc.clamp_trim(4, 4.1, 10) == (4, 4.5)
    assert vc.clamp_trim(2, 1, 10) == (2, 2.5)
    # A source shorter than the minimum keeps everything.
    assert vc.clamp_trim(0, 5, 0.3) == (0, 0.3)


# --- cue windows ---------------------------------------------------------------------


def cue(a, b, text="가"):
    return CaptionCue(a, b, text)


def test_cue_windows_shift_by_trim_and_divide_by_rate():
    assert vc.map_cue_windows([cue(3, 5)], 2, 8, 1) == [vc.CueWindow(1, 3, "가")]
    assert vc.map_cue_windows([cue(2, 6)], 0, 10, 2) == [vc.CueWindow(1, 3, "가")]


def test_cue_outside_the_trim_is_dropped_and_one_cut_by_it_is_clipped():
    cues = [cue(0, 2, "before"), cue(6, 8, "after"), cue(1, 3, "head"), cue(5, 9, "tail"), cue(3, 4, "in")]
    got = vc.map_cue_windows(cues, 2, 6, 1)
    assert [(w.text, w.start_sec, w.end_sec) for w in got] == [
        ("head", 0, 1),
        ("tail", 3, 4),
        ("in", 1, 2),
    ]


def test_blank_cues_are_dropped():
    assert vc.map_cue_windows([cue(0, 1, "  ")], 0, 5, 1) == []
    assert vc.sanitize_cues([cue(0, 1, " "), cue(0, 1, "x")]) == [cue(0, 1, "x")]


def test_cue_text_and_count_are_capped():
    long = vc.sanitize_cues([cue(0, 1, "가" * 900)])
    assert len(long[0].text) == vc.MAX_CUE_CHARS
    many = vc.sanitize_cues([cue(i, i + 1) for i in range(80)])
    assert len(many) == vc.MAX_CUES_PER_CLIP


def test_wrap_matches_the_editor_rule():
    assert vc.wrap_caption_text("aaa bbb ccc", 7) == "aaa bbb\nccc"
    assert vc.wrap_caption_text("  one  ", 28) == "one"
    assert vc.wrap_caption_text("긴단어는쪼개지않는다", 3) == "긴단어는쪼개지않는다"


# --- durations and limits (R7) ---------------------------------------------------------


def test_length_is_trimmed_span_over_rate_summed_in_order():
    clips = [
        clip(trim_in=1, trim_out=5),  # 4
        clip(trim_in=0, trim_out=8, playback_rate=2),  # 4
        clip(),  # 10
    ]
    plan = build(clips)
    assert plan.clip_durations == [4, 4, 10]
    assert plan.total_sec == 18


def render(clips, options=None, **kw):
    return vc.build_cut_render(
        clips, "/w/out.mov", options or vc.ExportOptions(), font_path="font.ttf", work_dir="/w", **kw
    )


def test_limits():
    with pytest.raises(CutLimitError):
        build([])
    with pytest.raises(CutLimitError):  # one graph never takes more than MAX_GRAPH_CLIPS inputs
        build([clip(source_duration=2)] * (vc.MAX_GRAPH_CLIPS + 1))
    with pytest.raises(CutLimitError):
        render([clip(source_duration=2)] * (vc.MAX_CLIPS + 1))
    with pytest.raises(CutLimitError):
        render([clip(source_duration=301)] * 2)
    build([clip(source_duration=9)] * vc.MAX_GRAPH_CLIPS)
    render([clip(source_duration=10)] * vc.MAX_CLIPS)  # 600 s exactly is allowed


# --- one render or several graphs joined (batch 2) -----------------------------------------


def test_a_cut_that_fits_one_graph_is_exactly_the_single_plan():
    clips = [clip(path=f"/w/{i}.mp4", caption=f"line {i}") for i in range(vc.MAX_GRAPH_CLIPS)]
    one = render(clips, vc.ExportOptions(format="mov"))
    plan = vc.build_cut_plan(
        clips, "/w/out.mov", vc.ExportOptions(format="mov"), font_path="font.ttf", work_dir="/w"
    )
    assert one.concat_args is None
    assert [s.args for s in one.segments] == [plan.args]
    assert one.text_files == plan.text_files and one.total_sec == plan.total_sec


def test_a_longer_cut_renders_groups_of_twenty_and_joins_them_by_stream_copy():
    clips = [clip(path=f"/w/{i}.mp4", source_duration=5, caption=f"line {i}") for i in range(25)]
    out = render(clips, vc.ExportOptions(format="mov"))

    assert len(out.segments) == 2
    first, second = out.segments
    assert first.args[-1] == "/w/segment_0.mp4" and second.args[-1] == "/w/segment_1.mp4"
    # Segments are MP4 whatever the export format; the join writes the asked-for container.
    assert first.args[-3:-1] == ["-f", "mp4"] and second.args[-3:-1] == ["-f", "mp4"]
    assert first.args.count("-i") == 20 and "/w/20.mp4" in second.args
    assert out.concat_args == [
        "-y", "-f", "concat", "-safe", "0", "-i", "/w/segments.txt",
        "-c", "copy", "-movflags", "+faststart", "-f", "mov", "/w/out.mov",
    ]
    assert out.text_files["/w/segments.txt"] == (
        "file '/w/segment_0.mp4'\nfile '/w/segment_1.mp4'\n"
    )
    assert out.clip_durations == [5.0] * 25 and out.total_sec == 125.0


def test_caption_files_of_different_groups_never_share_a_name():
    clips = [clip(path=f"/w/{i}.mp4", caption=f"line {i}") for i in range(25)]
    out = render(clips)
    captions = {k: v for k, v in out.text_files.items() if k != "/w/segments.txt"}
    assert len(captions) == 25
    assert captions["/w/cap0_0.txt"] == "line 0" and captions["/w/cap1_0.txt"] == "line 20"


# --- the graph -------------------------------------------------------------------------


def test_inputs_are_trimmed_in_source_time_in_timeline_order():
    plan = build([clip(path="/w/1.mp4", trim_in=1, trim_out=4), clip(path="/w/2.mp4")])
    a = plan.args
    first = a.index("/w/1.mp4")
    assert a[first - 5 : first + 1] == ["-ss", "1.000", "-t", "3.000", "-i", "/w/1.mp4"]
    assert first < a.index("/w/2.mp4")
    assert "concat=n=2:v=1:a=1[outv][outa]" in graph(plan)


def test_canvas_and_format_in_the_output():
    plan = build([clip()], vc.ExportOptions(format="mov", aspect="9:16", resolution=1080))
    g = graph(plan)
    assert "scale=1080:1920" in g and "pad=1080:1920" in g
    assert plan.args[-3:] == ["-f", "mov", "/tmp/out.mp4"]


def test_rate_uses_setpts_and_atempo():
    g = graph(build([clip(playback_rate=2)]))
    assert "setpts=0.500000*PTS" in g and "atempo=2.000000" in g
    g = graph(build([clip()]))
    assert ",setpts=" not in g and "atempo" not in g


def test_fades_and_volume_use_the_output_length():
    g = graph(build([clip(trim_in=0, trim_out=4, fade_in=1, fade_out=1, volume=0.5)]))
    assert "fade=t=in:st=0:d=1.000" in g and "fade=t=out:st=3.000:d=1.000" in g
    assert "volume=0.500" in g and "afade=t=out:st=3.000:d=1.000" in g


def test_audio_is_pinned_to_the_clip_length():
    g = graph(build([clip(trim_in=0, trim_out=6, playback_rate=2)]))
    assert "apad,atrim=duration=3.000" in g


def test_clip_without_audio_gets_a_silent_input_cut_to_its_trimmed_length():
    plan = build([clip(has_audio=False, trim_in=0, trim_out=6, playback_rate=2), clip()])
    a = plan.args
    i = a.index("anullsrc=channel_layout=stereo:sample_rate=48000")
    assert a[i - 5 : i] == ["-f", "lavfi", "-t", "6.000", "-i"]
    g = graph(plan)
    assert "[2:a]aresample" in g  # the silent input follows both clips
    assert "[1:a]aresample" in g  # the second clip keeps its own audio
    assert "atempo=2.000000" in g  # the silent track is sped up with the clip, once


def test_timed_cues_get_one_drawtext_each_with_an_output_time_window():
    c = clip(trim_in=2, trim_out=8, playback_rate=2, cues=[cue(2, 4, "첫째 줄"), cue(5, 6, "둘째 줄"), cue(9, 10, "밖")])
    plan = build([c], work_dir="/w")
    g = graph(plan)
    assert g.count("drawtext=") == 2
    assert "enable='between(t,0.000,1.000)'" in g
    assert "enable='between(t,1.500,2.000)'" in g
    assert plan.text_files == {"/w/cap_0_0.txt": "첫째 줄", "/w/cap_0_1.txt": "둘째 줄"}


def test_text_goes_through_files_and_is_not_expanded():
    plan = build([clip(cues=[cue(0, 1, "100% 'quoted': a,b")])], work_dir="/w")
    g = graph(plan)
    assert "100%" not in g and "quoted" not in g
    assert "textfile=/w/cap_0_0.txt:expansion=none" in g
    assert plan.text_files["/w/cap_0_0.txt"] == "100% 'quoted': a,b"


def test_clip_caption_shows_for_the_whole_clip_and_cues_win_over_it():
    whole = build([clip(caption="한 줄")], work_dir="/w")
    assert "enable=" not in graph(whole) and whole.text_files == {"/w/cap_0.txt": "한 줄"}
    both = build([clip(caption="joined", cues=[cue(0, 1, "timed")])], work_dir="/w")
    assert list(both.text_files.values()) == ["timed"]


def test_captions_off_draws_nothing():
    plan = build([clip(caption="x", cues=[cue(0, 1)])], captions_enabled=False)
    assert "drawtext" not in graph(plan) and plan.text_files == {}


def test_caption_size_and_wrap_follow_the_canvas():
    g = graph(build([clip(caption="가")], vc.ExportOptions(resolution=1080)))
    assert "fontsize=63" in g and "boxborderw=21" in g and "y=h-th-90" in g
    portrait = build([clip(caption="가나 다라 마바 사아 자차 카타 파하")], vc.ExportOptions(aspect="9:16"), work_dir="/w")
    assert max(len(line) for line in portrait.text_files["/w/cap_0.txt"].split("\n")) <= 16


# --- music bed (#1044 step 1) ---------------------------------------------------------


def bed(muted=None, duration=60.0, measured=None):
    return vc.MusicBed("/tmp/bed.mp3", duration, muted or [], measured)


def test_music_off_is_byte_identical_to_the_default():
    clips = [clip(caption="hi"), clip(has_audio=False, trim_in=1, trim_out=4, playback_rate=1.5)]
    assert build(clips).args == build(clips, music=None).args
    assert "amix" not in graph(build(clips))
    assert "loudnorm" not in graph(build(clips))


def test_music_adds_one_trimmed_input_after_the_clips_and_silent_stand_ins():
    plan = build([clip(), clip(has_audio=False)], music=bed(duration=30))
    assert plan.args.count("-i") == 4  # 2 clips, 1 silent, 1 bed
    at = plan.args.index("/tmp/bed.mp3")
    assert plan.args[at - 3 : at] == ["-t", "20.000", "-i"]
    g = graph(plan)
    assert "[3:a]aresample" in g and "[2:a]aresample" in g
    assert "amix=inputs=2:duration=first:normalize=0" in g
    assert "loudnorm=I=-14.0:TP=-2.0:LRA=11.0[outa]" in g
    assert "[outv]" in g


def test_envelope_fades_and_gain():
    env = vc.music_envelope([10.0], [[]], [False], 60.0)
    assert env == "0.5*clip(t/1.5,0,1)*clip((10.000-t)/2.0,0,1)"


def test_envelope_short_track_fades_at_the_track_end():
    env = vc.music_envelope([10.0, 10.0], [[], []], [False, False], 12.0)
    assert "clip((12.000-t)/2.0,0,1)" in env


def test_envelope_ducks_under_cues_offset_by_clip_start():
    env = vc.music_envelope([4.0, 6.0], [[], [(1.0, 2.0)]], [False, False], 60.0)
    assert "(1-0.75*clip(min((t-4.700)/0.300,(6.300-t)/0.300),0,1))" in env


def test_envelope_mutes_whole_clip_with_half_second_ramps():
    env = vc.music_envelope([4.0, 6.0], [[], []], [False, True], 60.0)
    assert env.endswith("*(1-clip(min((t-3.500)/0.500,(10.500-t)/0.500),0,1))")


def test_overlapping_windows_merge_and_long_lists_stay_shallow():
    env = vc.music_envelope([10.0], [[(1, 3), (2, 4)]], [False], 60.0)
    assert env.count("clip(min(") == 1
    many = [(i * 0.5, i * 0.5 + 0.2) for i in range(50)]
    env = vc.music_envelope([30.0] * 20, [many] * 20, [True] * 20, 600.0)
    assert len(env) < 100_000


def test_clip_with_a_lone_caption_ducks_the_whole_clip_and_cues_win():
    plan = build([clip(caption="line")], music=bed())
    assert "(t--0.300)/0.300" in graph(plan)
    plan = build([clip(caption="line", cues=[CaptionCue(1.0, 2.0, "x")])], music=bed())
    assert "(t-0.700)/0.300" in graph(plan)


def test_ducking_does_not_depend_on_captions_being_drawn():
    on = graph(build([clip(cues=[CaptionCue(1.0, 2.0, "x")])], music=bed()))
    off = graph(build([clip(cues=[CaptionCue(1.0, 2.0, "x")])], music=bed(), captions_enabled=False))
    assert on.split("volume='")[1].split("'")[0] == off.split("volume='")[1].split("'")[0]


def test_muted_flags_must_match_the_clips():
    with pytest.raises(CutLimitError):
        build([clip(), clip()], music=bed(muted=[True]))


def test_measure_pass_is_audio_only_and_prints_json():
    plan = build([clip(caption="x")], music=bed(), measure_only=True)
    g = graph(plan)
    assert "scale=" not in g and "drawtext" not in g and "concat=n=1:v=0:a=1[mix]" in g
    assert "print_format=json" in g
    assert plan.args[-4:] == ["-vn", "-f", "null", "-"]
    assert plan.text_files == {}


def test_measure_only_needs_music():
    with pytest.raises(ValueError):
        build([clip()], measure_only=True)


def test_pass_two_carries_the_measured_values():
    m = vc.LoudnormMeasure(-20.5, -3.2, 6.1, -30.6, 0.4)
    g = graph(build([clip()], music=bed(measured=m)))
    assert "measured_I=-20.5" in g and "offset=0.4" in g and "linear=true" in g
    assert "print_format" not in g


def test_parse_loudnorm_json():
    stderr = 'frame= 1\n[Parsed_loudnorm_0 @ 0x1] \n{\n "input_i" : "-20.50",\n "input_tp" : "-3.20",\n' \
             ' "input_lra" : "6.10",\n "input_thresh" : "-30.60",\n "output_i" : "-14.1",\n' \
             ' "target_offset" : "0.40"\n}\n'
    assert vc.parse_loudnorm_json(stderr) == vc.LoudnormMeasure(-20.5, -3.2, 6.1, -30.6, 0.4)
    with pytest.raises(ValueError):
        vc.parse_loudnorm_json("nothing here")
    with pytest.raises(ValueError):
        vc.parse_loudnorm_json('{"input_i":"-inf","input_tp":"-inf","input_lra":"0","input_thresh":"-70","target_offset":"0"}')


# --- merge #1057: the bed over a joined cut (rc4 renders long cuts in several graphs) -------------


def test_music_mix_args_lays_the_same_bed_over_the_joined_cut_and_copies_the_video():
    clips = [clip(caption="hi"), clip(trim_in=1, trim_out=4, playback_rate=1.5)]
    one_graph = graph(build(clips, music=bed(muted=[False, True])))
    args = vc.music_mix_args("/w/joined.mp4", "/w/cut.mov", clips, bed(muted=[False, True]), output_format="mov")
    g = args[args.index("-filter_complex") + 1]
    assert args[:3] == ["-y", "-i", "/w/joined.mp4"]
    assert args[args.index("/tmp/bed.mp3") - 3 : args.index("/tmp/bed.mp3")] == ["-t", "12.000", "-i"]
    assert g.startswith("[0:a]anull[mix];[1:a]aresample")
    # The same envelope and loudnorm as the one-graph path.
    assert g.split(";", 1)[1] == one_graph[one_graph.index("[2:a]aresample") :].replace("[2:a]", "[1:a]", 1)
    assert args[args.index("-c:v") + 1] == "copy" and args[-3:] == ["-f", "mov", "/w/cut.mov"]


def test_music_mix_args_measure_only_is_audio_only_to_null():
    args = vc.music_mix_args("/w/joined.mp4", "/w/cut.mp4", [clip()], bed(), output_format="mp4", measure_only=True)
    assert args[-6:] == ["-map", "[outa]", "-vn", "-f", "null", "-"]
    assert "print_format=json" in args[args.index("-filter_complex") + 1]


def test_build_cut_render_with_music_joins_to_joined_path_over_one_graph():
    clips = [clip() for _ in range(vc.MAX_GRAPH_CLIPS + 1)]
    render = vc.build_cut_render(clips, "/w/cut.mp4", vc.ExportOptions(), font_path="f.ttf", work_dir="/w", music=bed())
    assert render.joined_path == "/w/joined.mp4" and render.concat_args[-1] == "/w/joined.mp4"
    assert all("amix" not in s.args[s.args.index("-filter_complex") + 1] for s in render.segments)
    single = vc.build_cut_render(clips[:2], "/w/cut.mp4", vc.ExportOptions(), font_path="f.ttf", music=bed())
    assert single.joined_path is None and "amix" in graph(single.segments[0])

"""Audit P2.4: assembly polish (J/L cuts from the page, caption timing, scene-change dips, frame rate)."""

from app.core import rc3_captions, rc3_profiles, video_cut
from app.core import rc3_jl_cuts as jl
from app.core import rc3_scene_graph as sg
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import SHOTS as GRAPH_SHOTS
from tests.test_rc3_transitions import doc_for, with_kinds

SHOTS = ["SH1", "SH2"]


def clip(path, duration=5.0, **edits):
    return video_cut.CutClip(path=path, source_duration=duration, has_audio=True, **edits)


def page_clip(path, duration=5.0):
    """What the final cut page sends for a clip the PD did not trim: trimIn 0, trimOut its length."""
    return clip(path, duration, trim_in=0.0, trim_out=duration)


def cue(start, end, text):
    return video_cut.CaptionCue(start, end, text)


# --- J/L cuts ------------------------------------------------------------------------------


def test_the_pages_full_length_trims_count_as_untouched_only_with_the_fixes():
    lines = [[(1.0, 4.2)], []]
    clips = [page_clip("a"), page_clip("b")]
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, clips) == []
    found = jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, clips, fixes=True)
    assert [o["kind"] for o in found] == ["L"]
    # A real trim is still the PD's edit and left alone.
    trimmed = [clip("a", trim_in=0.0, trim_out=4.5), page_clip("b")]
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, trimmed, fixes=True) == []
    # J: the next speaker's clip sent from the page with trimIn 0.
    j_lines = [[(0.5, 2.0)], [(0.6, 3.0)]]
    found = jl.plan_overlaps(SHOTS, {"SH2": "shot_reverse_shot"}, j_lines, clips, fixes=True)
    assert found == [{"after": "SH1", "before": "SH2", "kind": "J", "sec": 1.0}]
    assert jl.plan_overlaps(SHOTS, {"SH2": "shot_reverse_shot"}, j_lines, clips) == []


def test_an_l_cut_stays_inside_the_line_and_carries_only_the_rest_of_it():
    # A 10 s clip whose line ends at 4.2 s: before, the 2 s cap moved the cut to 8 s, after the line.
    lines = [[(1.0, 4.2)], []]
    old = jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a", 10.0), clip("b")])
    assert old[0]["sec"] == 2.0  # cut at 8.0 s
    new = jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a", 10.0), clip("b")], fixes=True)
    assert new == [{"after": "SH1", "before": "SH2", "kind": "L", "sec": 0.9, "cutAt": 3.6}]
    out, layers = jl.apply_overlaps([clip("a", 10.0), clip("b")], SHOTS, new)
    assert out[0].trim_out == 3.6
    assert (layers[0].start, layers[0].length, layers[0].source_start) == (3.6, 0.9, 3.6)


def test_an_l_cut_is_skipped_when_the_listener_would_cut_the_line_off():
    lines = [[(1.0, 4.2)], [(0.3, 1.0)]]
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, lines, [clip("a"), clip("b")], fixes=True) == []
    # Without the fixes the line was cut short, as before.
    assert jl.plan_overlaps(SHOTS, {"SH2": "reaction"}, [[(1.0, 4.2)], [(0.8, 2.0)]], [clip("a"), clip("b")])


def test_an_l_cut_carries_the_caption_of_the_rest_of_the_line_only():
    a = clip("a", 10.0, cues=[cue(1.0, 4.2, "line"), cue(6.0, 7.0, "later")])
    overlaps = [{"after": "SH1", "before": "SH2", "kind": "L", "sec": 0.9, "cutAt": 3.6}]
    out, _ = jl.apply_overlaps([a, clip("b")], SHOTS, overlaps)
    assert [(c.start_sec, c.end_sec, c.text) for c in out[1].cues] == [(0.0, 0.6, "line")]


# --- captions ------------------------------------------------------------------------------


def test_a_short_cue_is_held_for_the_minimum_into_the_gap_after_it():
    cues, short = rc3_captions.fit([cue(1.0, 1.3, "Hi")], 0.0, 5.0)
    assert (cues[0].start_sec, cues[0].end_sec) == (1.0, 1.83) and short == []


def test_a_long_cue_gets_the_time_to_read_it_and_never_runs_into_the_next():
    text = "가" * 24  # 2 s at 12 characters a second
    cues, short = rc3_captions.fit([cue(1.0, 2.0, text), cue(3.5, 4.0, "ok")], 0.0, 6.0)
    assert (cues[0].start_sec, cues[0].end_sec) == (1.0, 3.0)
    # The next cue would start under it: it grows backwards instead, after the cue before.
    cues, short = rc3_captions.fit([cue(0.0, 0.5, "a"), cue(1.0, 2.0, text), cue(2.2, 3.5, "next")], 0.0, 6.0)
    assert cues[1].end_sec == 2.16 and cues[1].start_sec == 0.87
    assert cues[0].end_sec == 0.83
    assert short == [{"text": text, "sec": 1.29, "need": 2.0}]


def test_an_english_cue_is_read_faster_by_the_letter():
    assert rc3_captions.needed("가" * 34) == 34 / 12 and rc3_captions.needed("x" * 34) == 2.0
    assert rc3_captions.needed("Arthur, 가자") == rc3_captions.MIN_SEC  # one Hangul letter: the Korean speed


def test_spaces_are_not_counted_and_a_cue_never_leaves_the_clip():
    assert rc3_captions.chars("a b  c") == 3
    cues, short = rc3_captions.fit([cue(4.6, 4.9, "end")], 0.0, 5.0)
    assert (cues[0].start_sec, cues[0].end_sec) == (4.17, 5.0) and short == []
    cues, short = rc3_captions.fit([cue(0.1, 0.4, "a")], 0.0, 0.5)
    assert (cues[0].start_sec, cues[0].end_sec) == (0.0, 0.5)
    assert short[0]["need"] == rc3_captions.MIN_SEC


def test_the_cut_fits_each_clips_cues_inside_its_trim():
    clips = [
        clip("a", cues=[cue(1.0, 1.2, "Hi")], trim_in=0.5, trim_out=1.5),
        clip("b"),
    ]
    out, report = cut_handler._fit_captions(clips)
    assert (out[0].cues[0].start_sec, out[0].cues[0].end_sec) == (0.67, 1.5)
    assert out[1] is clips[1]
    assert report == []


# --- dips and frame rate -------------------------------------------------------------------


def test_a_scene_change_dips_only_with_the_assembly_switch():
    graph = with_kinds(staging_reply("SC1", GRAPH_SHOTS), "scene_change", "cut_in", "time_skip")
    assert sg.dip_boundaries(doc_for(graph)) == {"SH3"}
    assert sg.dip_boundaries(doc_for(graph), scene_changes=True) == {"SH1", "SH3"}


def test_the_export_keeps_the_frame_rate_it_is_given():
    clips = [clip("/a.mp4"), clip("/b.mp4")]
    default = video_cut.build_cut_render(clips, "/w/o.mp4", video_cut.ExportOptions(), font_path="f.ttf", work_dir="/w")
    assert "fps=30," in " ".join(default.segments[0].args)
    options = video_cut.ExportOptions(fps=24)
    render = video_cut.build_cut_render(clips, "/w/o.mp4", options, font_path="f.ttf", work_dir="/w")
    joined = " ".join(render.segments[0].args)
    assert "fps=24," in joined and "fps=30," not in joined


def test_rc3_v3_turns_on_the_assembly_switches():
    v3 = rc3_profiles.PROFILES["rc3.v3"]
    for name in ("rc3_assembly_enabled", "rc3_transitions_enabled", "rc3_jl_cuts_enabled", "rc3_mouth_rules_enabled"):
        assert v3[name] is True
        assert name not in rc3_profiles.PROFILES["rc3.v2"]


# --- the closed-mouth render (VOX-15) ------------------------------------------------------


def test_the_closed_mouth_render_drops_quoted_copies_of_the_line_only_with_the_switch(monkeypatch):
    from app.prompts.rc3_shot_rules import NOBODY_SPEAKS
    from app.workers.handlers import rc3_clip_generation as clip_handler

    submit = clip_handler.VideoSubmitRequest(
        prompt='Mira shouts "Help me, now!" at the door.; Mira speaks: {Help me, now!}\nSTAGING',
        image_url="https://cdn/f.png", duration=5, aspect_ratio="16:9",
    )
    monkeypatch.setattr(clip_handler.settings, "rc3_assembly_enabled", False)
    assert '"Help me, now!"' in clip_handler._without_audio(submit, "Help me, now!").prompt
    monkeypatch.setattr(clip_handler.settings, "rc3_assembly_enabled", True)
    prompt = clip_handler._without_audio(submit, "Help me, now!").prompt
    assert prompt == f"Mira shouts {clip_handler.SILENT_LINE} at the door.\nSTAGING\n{NOBODY_SPEAKS}"


def test_a_short_line_is_removed_only_where_it_is_quoted():
    from app.workers.handlers import rc3_clip_generation as clip_handler

    assert clip_handler._without_line("No. She says 'No' and leaves.", "No") == (
        f"No. She says {clip_handler.SILENT_LINE} and leaves."
    )
    assert clip_handler._without_line("Run, run now.", "") == "Run, run now."

"""Pure lip-sync core (#1009). Ported from the probe tests, plus the new checks."""

from __future__ import annotations

import pytest

from app.core.lipsync_warp import (
    STREAM_TIMESTAMPS,
    STRETCH_OUT_OF_RANGE,
    SYNC_OVER_LIMIT,
    XFADE_S,
    beat_timing,
    build_swap_args,
    build_warp_args,
    delivery_tag,
    evaluate,
    seamless_segments,
    stream_problem,
    tagged_line,
    word_check,
    word_errors_ms,
)


def _w(text: str, start: float, end: float) -> dict:
    return {"text": text, "start": start, "end": end}


# Run 2's real transcripts (F1-angry, Rachel), trimmed to four words.
REF = [_w("감히", 0.30, 0.44), _w("해?", 1.60, 1.72), _w("다시는", 2.14, 2.44), _w("않겠다.", 2.98, 3.40)]
SEED = [_w("감히", 0.58, 0.72), _w("해?", 2.06, 2.16), _w("다시는", 3.10, 3.46), _w("않겠다.", 4.16, 4.68)]


# --- word_check (D7) ----------------------------------------------------------------------

def test_word_check_exact_line_passes():
    ok, cer = word_check("감히 해? 다시는 않겠다.", SEED)
    assert ok and cer == 0.0


def test_word_check_tolerates_one_misheard_syllable():
    heard = [_w("감이", 0.58, 0.72), *SEED[1:]]  # 감히 -> 감이, seen in the probe
    ok, cer = word_check("감히 해? 다시는 않겠다.", heard)
    assert ok and 0 < cer <= 0.15


def test_word_check_rejects_a_different_sentence():
    other = [_w("형", 0.5, 0.6), _w("진짜로", 0.7, 1.0), _w("멈출", 1.1, 1.4), _w("거야", 1.5, 1.8)]
    ok, cer = word_check("감히 해? 다시는 않겠다.", other)
    assert not ok and cer > 0.15


def test_word_check_rejects_word_count_mismatch_and_empty():
    assert not word_check("감히 해? 다시는 않겠다.", SEED[:3])[0]
    assert not word_check("", SEED)[0]


# --- seamless warp (D8) --------------------------------------------------------------------

def test_seamless_joins_inside_phrase_and_splits_at_the_pause():
    ref = [_w("감히", 0.30, 0.44), _w("내", 0.54, 0.60), _w("다시는", 2.14, 2.44)]
    seed = [_w("감히", 0.58, 0.72), _w("내", 0.82, 0.88), _w("다시는", 3.10, 3.46)]
    a, b, c = seamless_segments(ref, seed)
    # 감히|내 gap is 0.10s on both tracks: joined at the midpoint, overlapping by one crossfade.
    assert a["fade_out"] and b["fade_in"]
    assert a["ref_end"] - b["ref_start"] == pytest.approx(XFADE_S, abs=1e-3)
    assert a["seed_end"] - b["seed_start"] == pytest.approx(XFADE_S, abs=1e-3)
    # 내|다시는 is a real pause: split, no fades, seam in silence.
    assert not b["fade_out"] and not c["fade_in"]

    args = build_warp_args("a.mp3", "o.wav", [a, b, c], 5.0)
    graph = args[args.index("-filter_complex") + 1]
    assert graph.count("afade=t=out") == 1 and graph.count("afade=t=in") == 1


def test_first_word_and_words_after_a_pause_keep_their_onset():
    # S02_SH05 (#1009): STT put 당장 at 0.18s, audible from ~0.05s. A 40ms lead cut at 0.14s.
    ref = [_w("당장", 0.18, 0.40), _w("나가라.", 0.50, 0.82), _w("내", 1.72, 1.78)]
    seed = [_w("당장", 0.86, 1.16), _w("나가라.", 1.30, 1.66), _w("내", 2.72, 2.82)]
    a, b, c = seamless_segments(ref, seed)
    assert a["ref_start"] == 0.0 and a["seed_start"] == pytest.approx(0.68)  # 0.18s lead, both
    assert c["ref_start"] == pytest.approx(1.52) and c["seed_start"] == pytest.approx(2.52)
    # Never into the previous piece's tail.
    assert c["ref_start"] >= b["ref_end"] and c["seed_start"] >= b["seed_end"]


def test_short_gap_keeps_the_short_lead():
    # 0.16s gap on the ref (not joined), 0.30s on Seedance: the tail leaves 0.08s, so the lead
    # is min(0.20, 0.08, 0.22) = 0.08 on both tracks.
    ref = [_w("a", 0.0, 0.30), _w("b", 0.46, 0.70)]
    seed = [_w("a", 0.0, 0.30), _w("b", 0.60, 0.90)]
    _, b = seamless_segments(ref, seed)
    assert b["ref_start"] == pytest.approx(0.38) and b["seed_start"] == pytest.approx(0.52)


def test_seamless_tempo_maps_reference_length_onto_seedance_length():
    first = seamless_segments(REF, SEED)[0]
    ref_len = first["ref_end"] - first["ref_start"]
    seed_len = first["seed_end"] - first["seed_start"]
    assert ref_len / first["tempo"] == pytest.approx(seed_len, abs=1e-3)


def test_seamless_tolerates_misheard_text_but_not_a_count_mismatch():
    misheard = [{**SEED[0], "text": "감이"}, *SEED[1:]]
    assert len(seamless_segments(REF, misheard)) == 4
    with pytest.raises(ValueError):
        seamless_segments(REF, SEED[:3])
    with pytest.raises(ValueError):
        seamless_segments([], [])


def test_warp_args_one_chain_per_piece_and_pinned_graph():
    args = build_warp_args("a.mp3", "o.wav", seamless_segments(REF, SEED), 5.04)
    graph = args[args.index("-filter_complex") + 1]
    assert graph.count("atempo=") == 4
    # The silent bed anchors the mix at t=0 (without it every word landed 0.54s early) and
    # `duration=first` makes the bed set the length.
    assert graph.startswith("anullsrc=r=44100:cl=mono,atrim=end=5.040[bed]")
    assert "[bed][p0][p1][p2][p3]amix=inputs=5:normalize=0:duration=first" in graph
    assert "adelay=380:all=1" in graph  # first word placed at 0.58s - 0.20s pause lead
    # Audio-only WAV with rebuilt timestamps — the one-pass mp4 wrote a corrupt start_time.
    assert graph.endswith("atrim=end=5.040,asetpts=N/SR/TB[a]")
    assert "-c:v" not in args and args[-1] == "o.wav"


def test_swap_args_copy_video_and_pin_maps():
    args = build_swap_args("v.mp4", "line.wav", "o.mp4")
    assert args[args.index("-map") + 1] == "0:v:0"
    assert args[args.index("-map", args.index("-map") + 1) + 1] == "1:a:0"
    assert args[args.index("-c:v") + 1] == "copy"
    assert args[args.index("-af") + 1] == "apad"
    assert "-shortest" in args and args[-1] == "o.mp4"


# --- checks (D10) -------------------------------------------------------------------------

GOOD_STREAM = {"start_time": 0.0, "duration": 5.02, "video_duration": 5.04}


def test_stream_problem_catches_the_two_ffmpeg_traps():
    assert stream_problem(0.0, 5.02, 5.04) is None
    assert stream_problem(2e14, -1.0, 5.04)  # corrupt start_time
    assert stream_problem(0.54, 5.04, 5.04)  # whole line pulled 0.54s early
    assert stream_problem(None, None, 5.04) == "no audio stream"


def test_evaluate_passes_a_clean_attempt():
    segments = seamless_segments(REF, SEED)
    shipped = [_w(w["text"], w["start"] + 0.03, w["end"]) for w in SEED]
    assert evaluate(segments, shipped, SEED, GOOD_STREAM) == []


def test_evaluate_reports_each_reason():
    segments = seamless_segments(REF, SEED)
    late = [_w(w["text"], w["start"] + 0.14, w["end"]) for w in SEED]
    assert evaluate(segments, late, SEED, GOOD_STREAM) == [SYNC_OVER_LIMIT]
    early = [_w(w["text"], w["start"] - 0.06, w["end"]) for w in SEED]
    assert evaluate(segments, early, SEED, GOOD_STREAM) == [SYNC_OVER_LIMIT]
    assert evaluate(segments, SEED[:3], SEED, GOOD_STREAM) == [SYNC_OVER_LIMIT]
    assert evaluate(segments, SEED, SEED, None) == [STREAM_TIMESTAMPS]
    bad_stream = {**GOOD_STREAM, "start_time": 0.54}
    assert evaluate(segments, SEED, SEED, bad_stream) == [STREAM_TIMESTAMPS]

    slow = [{**s, "tempo": 1.6} for s in segments]
    assert evaluate(slow, SEED, SEED, GOOD_STREAM) == [STRETCH_OUT_OF_RANGE]
    fast = [{**s, "tempo": 0.6} for s in segments]
    assert evaluate(fast, SEED, SEED, GOOD_STREAM) == [STRETCH_OUT_OF_RANGE]


def test_evaluate_boundary_is_inclusive():
    segments = [{**s, "tempo": 1.35} for s in seamless_segments(REF, SEED)]
    late = [_w(w["text"], w["start"] + 0.125, w["end"]) for w in SEED]
    assert evaluate(segments, late, SEED, GOOD_STREAM) == []
    early = [_w(w["text"], w["start"] - 0.045, w["end"]) for w in SEED]
    assert evaluate(segments, early, SEED, GOOD_STREAM) == []


def test_evaluate_late_audio_is_allowed_more_than_early():
    # S02_SH05 (#1009): first word +100ms late, heard as in sync by PD. Was a fail at 80ms.
    segments = seamless_segments(REF, SEED)
    offsets = [0.100, 0.0, 0.020, -0.020]
    shipped = [_w(w["text"], w["start"] + d, w["end"]) for w, d in zip(SEED, offsets)]
    assert evaluate(segments, shipped, SEED, GOOD_STREAM) == []
    shipped[1] = _w(SEED[1]["text"], SEED[1]["start"] - 0.10, SEED[1]["end"])
    assert evaluate(segments, shipped, SEED, GOOD_STREAM) == [SYNC_OVER_LIMIT]


def test_word_errors_ms():
    shipped = [_w(w["text"], w["start"] + 0.02, w["end"]) for w in SEED]
    assert word_errors_ms(shipped, SEED) == [20, 20, 20, 20]
    assert word_errors_ms(SEED[:2], SEED) is None


# --- delivery tag (D6) --------------------------------------------------------------------

def test_delivery_tag_precedence_and_brackets():
    assert delivery_tag("angry", "울먹이며") == "[angry]"      # PD override wins
    assert delivery_tag("[whispering]", None) == "[whispering]"  # no double brackets
    assert delivery_tag(None, "울먹이며") == "[울먹이며]"        # parsed emotion as written
    assert delivery_tag("  ", None) == ""                        # empty tag is valid
    assert delivery_tag(None, None) == ""


def test_delivery_tag_english_mapping_with_passthrough():
    assert delivery_tag(None, "울먹이며", english=True) == "[tearful]"
    assert delivery_tag(None, "처음 보는 감정", english=True) == "[처음 보는 감정]"
    assert delivery_tag("[]", None) == ""


def test_tagged_line():
    assert tagged_line("[angry]", "감히") == "[angry] 감히"
    assert tagged_line("", "감히") == "감히"


# --- measured timing (R20) ----------------------------------------------------------------

def test_beat_timing_splits_words_by_beat_word_count():
    words = [_w("a", 0.5, 0.7), _w("b", 0.8, 1.0), _w("c", 2.0, 2.3), _w("d", 2.4, 2.9)]
    beats = [{"id": "b1", "text": "a b"}, {"id": "b2", "text": "c d"}]
    assert beat_timing(beats, words) == [
        {"beatId": "b1", "startSec": 0.5, "endSec": 1.0},
        {"beatId": "b2", "startSec": 2.0, "endSec": 2.9},
    ]


def test_beat_timing_falls_back_to_character_share_when_counts_differ():
    words = [_w(str(i), i * 0.5, i * 0.5 + 0.4) for i in range(6)]
    beats = [{"id": "b1", "text": "가나다라"}, {"id": "b2", "text": "마바"}]  # 4:2 chars
    out = beat_timing(beats, words)
    assert [o["beatId"] for o in out] == ["b1", "b2"]
    assert out[0]["startSec"] == 0.0 and out[0]["endSec"] == pytest.approx(1.9)  # words 0-3
    assert out[1]["startSec"] == 2.0 and out[1]["endSec"] == pytest.approx(2.9)


def test_beat_timing_empty_inputs():
    assert beat_timing([], [_w("a", 0, 1)]) == []
    assert beat_timing([{"id": "b1", "text": "a"}], []) == []


def test_speak_prompt_suffix():
    from app.core.lipsync_warp import speak_prompt

    assert speak_prompt("A woman turns.", "도와줘!") == "A woman turns.; the character speaks: {도와줘!}"

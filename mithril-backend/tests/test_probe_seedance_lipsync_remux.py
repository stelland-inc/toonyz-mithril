"""Tests for the pure half of the Seedance re-voice + remux probe.

Generation is paid and cannot run in CI. The alignment math and the verdict are
what decide go / no-go, so those are pinned here on synthetic envelopes.
"""

from __future__ import annotations

import numpy as np

from scripts.probe_seedance_lipsync_remux import (
    CRITERIA,
    HOP_SECONDS,
    best_lag,
    build_plan,
    build_remux_args,
    pacing,
    place,
    speech_bounds,
    verdict,
)


def _speech(length: int, start: int, syllables: list[int], gap: int = 3) -> np.ndarray:
    """Envelope with bursts of the given widths, separated by `gap` hops of silence."""
    env = np.zeros(length, dtype=np.float32)
    pos = start
    for i, width in enumerate(syllables):
        env[pos: pos + width] = 0.5 + 0.1 * (i % 3)
        pos += width + gap
    return env


SYLLABLES = [6, 4, 8, 5, 7, 4, 9, 6, 5, 8]


def test_speech_bounds_and_silence():
    env = _speech(250, 40, SYLLABLES)
    start, end = speech_bounds(env)
    assert start == 40
    assert end == 40 + sum(SYLLABLES) + 3 * (len(SYLLABLES) - 1)
    assert speech_bounds(np.zeros(50)) is None


def test_best_lag_sign_means_other_is_late():
    ref = _speech(250, 40, SYLLABLES)
    late = np.roll(ref, 7)
    lag, r = best_lag(ref, late, 20)
    assert lag == 7
    assert r > 0.99


def test_place_delays_and_trims():
    env = np.arange(1, 6, dtype=np.float32)
    assert place(env, 2, 6).tolist() == [0, 0, 1, 2, 3, 4]
    assert place(env, -2, 6).tolist() == [3, 4, 5, 0, 0, 0]


def test_pacing_same_speed_only_onset_differs():
    eleven = _speech(150, 5, SYLLABLES)
    seed = _speech(250, 60, SYLLABLES)  # Seedance starts 1.1s later, same pace
    result = pacing(seed, eleven)
    assert result["span_ratio"] == 1.0
    assert result["shift_s"] == round(55 * HOP_SECONDS, 3)
    assert result["residual_ms"] == 0
    assert result["drift_ms"] == 0


def test_pacing_detects_a_slower_line():
    eleven = _speech(150, 5, SYLLABLES)
    seed = _speech(350, 60, [round(w * 1.4) for w in SYLLABLES], gap=4)
    result = pacing(seed, eleven)
    assert result["span_ratio"] > CRITERIA["span_ratio_hi"]
    assert result["drift_ms"] != 0


def test_remux_args_shift_both_ways():
    later = build_remux_args("v.mp4", "a.mp3", "o.mp4", 0.75)
    assert later[later.index("-af") + 1] == "adelay=750:all=1,apad"
    earlier = build_remux_args("v.mp4", "a.mp3", "o.mp4", -0.2)
    assert earlier[earlier.index("-af") + 1] == "atrim=start=0.200,asetpts=PTS-STARTPTS,apad"
    # Same pinning as dialogue_mux.build_mux_args: video from input 0, audio from 1.
    assert later[later.index("-map") + 1] == "0:v:0"
    assert "-shortest" in later


def test_plan_default_is_fifteen_revoiced_plus_five_controls():
    plan = build_plan(3, 1, None)
    assert sum(p["arm"] == "revoice" for p in plan) == 15
    assert sum(p["arm"] == "control" for p in plan) == 5


def _row(ratio, drift, residual, remux=None):
    row = {"pacing": {"span_ratio": ratio, "drift_ms": drift, "residual_ms": residual}}
    if remux is not None:
        row["lipsync"] = {"remux": remux, "ceiling": remux + 0.05, "null": 0.0}
    return row


def test_verdict_go_needs_all_three():
    good = [_row(1.0, 0, 20, 0.6), _row(1.02, 20, 40, 0.55), _row(0.97, -20, 0, 0.62)]
    controls = [{"lipsync": {"control": 0.1}}, {"lipsync": {"control": 0.15}}]
    v = verdict(good, controls, submits=5, rejects=0)
    assert v["pacing_pass"] and v["alignment_pass"] and v["lipsync_pass"] and v["go"]

    repaced = [_row(1.3, 200, 20, 0.6)] * 3
    assert verdict(repaced, controls, 3, 0)["go"] is False

    no_gain = [_row(1.0, 0, 0, 0.12)] * 3
    assert verdict(no_gain, controls, 3, 0)["lipsync_pass"] is False


def test_verdict_unscored_lipsync_is_not_a_go():
    v = verdict([_row(1.0, 0, 0)] * 3, [], 3, 0)
    assert v["pacing_pass"] and v["alignment_pass"]
    assert v["lipsync_pass"] is None
    assert v["go"] is False


# --- warp -----------------------------------------------------------------

import pytest  # noqa: E402

from scripts.probe_seedance_lipsync_remux import (  # noqa: E402
    build_warp_args,
    group_words,
    warp_segments,
)

# Run 2's real transcripts (F1-angry, Rachel), trimmed to four words.
REF = [
    {"text": "감히", "start": 0.30, "end": 0.44},
    {"text": "해?", "start": 1.60, "end": 1.72},
    {"text": "다시는", "start": 2.14, "end": 2.44},
    {"text": "않겠다.", "start": 2.98, "end": 3.40},
]
SEED = [
    {"text": "감히", "start": 0.58, "end": 0.72},
    {"text": "해?", "start": 2.06, "end": 2.16},
    {"text": "다시는", "start": 3.10, "end": 3.46},
    {"text": "않겠다.", "start": 4.16, "end": 4.68},
]


def test_group_words_splits_sentences_on_punctuation():
    assert group_words(REF, "sentence") == [[0, 1], [2, 3]]
    assert group_words(REF, "word") == [[0], [1], [2], [3]]


def test_warp_places_each_piece_where_seedance_said_it():
    segments = warp_segments(REF, SEED, "sentence")
    assert [s["text"] for s in segments] == ["감히 해?", "다시는 않겠다."]
    first = segments[0]
    # Same lead on both sides, so the piece starts exactly at Seedance's onset minus lead.
    assert first["seed_start"] == pytest.approx(0.58 - 0.04)
    # Seedance said the first sentence slower, so the piece is slowed: tempo < 1.
    assert first["tempo"] < 1.0
    ref_len = first["ref_end"] - first["ref_start"]
    seed_len = first["seed_end"] - first["seed_start"]
    assert ref_len / first["tempo"] == pytest.approx(seed_len, abs=1e-3)


def test_warp_refuses_a_different_line():
    other = [{**w, "text": "다른"} for w in SEED]
    with pytest.raises(ValueError):
        warp_segments(REF, other, "word")


def test_warp_args_one_chain_per_piece_and_pinned_maps():
    segments = warp_segments(REF, SEED, "word")
    args = build_warp_args("a.mp3", "o.wav", segments, 5.04)
    graph = args[args.index("-filter_complex") + 1]
    assert graph.count("atempo=") == 4
    # Silent bed + 4 pieces; the bed anchors the mix at t=0 (without it every word
    # landed 0.54s early) and `duration=first` makes the bed set the length.
    assert graph.startswith("anullsrc=r=44100:cl=mono,atrim=end=5.040[bed]")
    assert "[bed][p0][p1][p2][p3]amix=inputs=5:normalize=0:duration=first" in graph
    assert "adelay=540:all=1" in graph  # 감히 placed at 0.58s - 0.04s lead
    # Audio-only WAV, trimmed to the clip and with rebuilt timestamps — the
    # one-pass mp4 version wrote a corrupt audio start_time and stalled playback.
    assert graph.endswith("atrim=end=5.040,asetpts=N/SR/TB[a]")
    assert "-c:v" not in args and args[-1] == "o.wav"


def test_seamless_joins_inside_phrase_and_splits_at_the_pause():
    from scripts.probe_seedance_lipsync_remux import XFADE_S, seamless_segments

    ref = [{"text": "감히", "start": 0.30, "end": 0.44}, {"text": "내", "start": 0.54, "end": 0.60},
           {"text": "다시는", "start": 2.14, "end": 2.44}]
    seed = [{"text": "감히", "start": 0.58, "end": 0.72}, {"text": "내", "start": 0.82, "end": 0.88},
            {"text": "다시는", "start": 3.10, "end": 3.46}]
    a, b, c = seamless_segments(ref, seed)
    # 감히|내 gap is 0.10s on both tracks: joined at the midpoint, overlapping by one crossfade.
    assert a["fade_out"] and b["fade_in"]
    assert a["ref_end"] - b["ref_start"] == pytest.approx(XFADE_S, abs=1e-3)
    assert a["seed_end"] - b["seed_start"] == pytest.approx(XFADE_S, abs=1e-3)
    # 내|다시는 is a real pause: split, no fades, seam in silence.
    assert not b["fade_out"] and not c["fade_in"]

    graph = build_warp_args("a.mp3", "o.wav", [a, b, c], 5.0)
    graph = graph[graph.index("-filter_complex") + 1]
    assert graph.count("afade=t=out") == 1 and graph.count("afade=t=in") == 1

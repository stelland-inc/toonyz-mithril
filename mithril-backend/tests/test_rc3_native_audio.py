"""RC3 native audio pure core (#1041)."""

from __future__ import annotations

from app.core.lipsync_warp import word_check
from app.core.rc3_native_audio import (
    PATH_EFFECTS,
    PATH_MULTI,
    PATH_SINGLE,
    PATH_TODAY,
    SOUND_SUFFIX,
    SOUND_SUFFIX_NO_LINE,
    audio_roster,
    exact_check,
    heard_speech,
    route,
    speak_lines_prompt,
    speaker_groups,
    with_sound_suffix,
)


def _line(speaker, text="안녕 하세요", beat="b1"):
    return {"beat_id": beat, "text": text, "speaker": speaker}


def _w(text):
    return {"text": text, "start": 0.0, "end": 0.1}


def test_route_table():
    assert route({"lines": []}) == PATH_EFFECTS
    assert route({"lines": [_line("C_A"), _line("C_A")]}) == PATH_SINGLE
    assert route({"lines": [_line("C_A"), _line("C_B")]}) == PATH_MULTI
    assert route({"lines": [_line(s) for s in ("C_A", "C_B", "C_C")]}) == PATH_MULTI


def test_route_narrator_and_too_many_speakers_stay_today():
    assert route({"lines": [_line("C_A"), _line(None)]}) == PATH_TODAY
    assert route({"lines": [_line(None)]}) == PATH_TODAY
    assert route({"lines": [_line(s) for s in ("C_A", "C_B", "C_C", "C_D")]}) == PATH_TODAY


def test_speaker_groups_order():
    lines = [_line("B", beat="1"), _line("A", beat="2"), _line("B", beat="3")]
    groups = speaker_groups(lines)
    assert list(groups) == ["B", "A"]
    assert [x["beat_id"] for x in groups["B"]] == ["1", "3"]


def test_exact_check_pass_ignores_punctuation_and_spacing():
    ok, cer, heard = exact_check(["감히 해?", "다시는 않겠다."], [_w("감히"), _w("해"), _w("다시는"), _w("않겠다")])
    assert ok and cer == 0 and heard == "감히 해 다시는 않겠다"


def test_exact_check_fails_on_stt_mishearing_that_the_warp_check_allows():
    texts = ["감히 해? 다시는 않겠다 정말로 그렇게 하지 않겠다"]
    words = [_w("감이"), _w("해"), _w("다시는"), _w("않겠다"), _w("정말로"), _w("그렇게"), _w("하지"), _w("않겠다")]
    ok, cer, _ = exact_check(texts, words)
    assert not ok and 0 < cer <= 0.15
    assert word_check(texts[0], words)[0]


def test_exact_check_fails_on_extra_or_missing_words():
    assert not exact_check(["가 나"], [_w("가"), _w("나"), _w("다")])[0]
    assert not exact_check(["가 나"], [_w("가")])[0]
    assert not exact_check(["가 나"], [])[0]
    assert not exact_check([""], [])[0]


def test_exact_check_word_count_must_match():
    # Same letters, split differently by STT.
    assert not exact_check(["가나"], [_w("가"), _w("나")])[0]


def test_heard_speech():
    assert not heard_speech([])
    assert not heard_speech([_w("..."), _w(" ")])
    assert heard_speech([_w("네")])


def test_strings():
    assert with_sound_suffix("P", has_line=True) == f"P; {SOUND_SUFFIX}"
    assert with_sound_suffix("P", has_line=False) == f"P; {SOUND_SUFFIX_NO_LINE}"
    assert "music" in SOUND_SUFFIX and "music" in SOUND_SUFFIX_NO_LINE
    lines = [_line("Tae", "가 나"), _line("Mina", "다")]
    assert speak_lines_prompt("P", lines) == "P; in order, Tae says: {가 나}; Mina says: {다}"
    assert audio_roster(["Tae", "Mina"]) == "Audio 1: Tae (voice). Audio 2: Mina (voice)."


def test_join_reference_args_gaps_between_lines_and_pads_the_end():
    from app.core.rc3_native_audio import join_reference_args, speaker_label

    args = join_reference_args(["a.mp3", "b.mp3", "c.mp3"], "out.mp3")
    assert args[args.index("-i") + 1] == "a.mp3" and args.count("-i") == 3
    graph = args[args.index("-filter_complex") + 1]
    assert graph.count("apad=pad_dur=0.3") == 2  # between lines, not after the last
    assert "concat=n=3:v=0:a=1" in graph and "apad=whole_dur=2.0" in graph
    assert args[-1] == "out.mp3"
    one = join_reference_args(["a.mp3"], "o.mp3")
    assert "pad_dur" not in one[one.index("-filter_complex") + 1]
    assert speaker_label({"C_A": " Tae "}, "C_A", 1) == "Tae"
    assert speaker_label({}, "C_A", 2) == "Speaker 2"

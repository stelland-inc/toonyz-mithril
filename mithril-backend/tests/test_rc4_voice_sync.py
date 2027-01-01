"""Owner review of clip 3-3, 2026-12-20 (``app/core/rc4_voice_sync.py``, ``rc4_clip_review_words_enabled``): a take that
says part of its line twice is made again, and each speaker's line is laid where that speaker's mouth says it. Word times
are the real ones of 3-3 (사방신 ep.1); English lines check that nothing reads a language. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import lipsync_warp as warp
from app.core import rc4_voice_sync as vs
from app.workers.handlers import lipsync_dialogue, rc3_lipsync
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio
from tests.test_audio_v5 import done_clip, revoice_env
from tests.test_rc3_clip_handler import env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, lip  # noqa: F401


def _w(*spans):
    return [{"text": t, "start": a, "end": b} for t, a, b in spans]


NARIN = "잠깐… 지금, 뭐라고…?"
EUNHO = "보고 싶었어. 자격을 만드느라 좀 걸렸지만… 우리 이제 결혼하자."
# The take of 3-3 as its transcript heard it: "지금 뭐라고?" twice.
TAKE_33 = _w(("잠깐,", 0.34, 0.78), ("지금", 1.52, 1.78), ("뭐라고?", 2.2, 2.56), ("지금", 3.36, 3.56), ("뭐라고?", 3.7, 4.06))
# What the render of 3-3 said: the lines, with "응." and "허!" between them.
HEARD_33 = _w(("잠깐,", 0.8, 1.12), ("지금", 2.2, 2.42), ("뭐라고?", 3.12, 3.52), ("응.", 4.18, 4.28), ("허!", 5.82, 6.02),
              ("보고", 7.24, 7.4), ("싶었어.", 7.54, 7.9), ("자격을", 8.76, 9.04), ("만드나", 9.12, 9.4), ("좀", 9.5, 9.56),
              ("걸렸지만.", 9.66, 10.14), ("우리", 11.78, 11.88), ("이제", 11.92, 12.26), ("결혼하자.", 12.42, 12.8))


def test_a_take_that_says_part_of_its_line_twice_repeats():
    assert vs.repeats(NARIN, TAKE_33)
    assert not vs.repeats(NARIN, TAKE_33[:3])
    assert vs.repeats("Wait, what did you say?", _w(("Wait", 0, 1), ("what", 1, 2), ("what", 2, 3), ("did", 3, 4)))


def test_a_repeat_the_line_itself_has_or_a_one_letter_sound_is_not_one():
    assert not vs.repeats("No, no, no!", _w(("No", 0, 1), ("no", 1, 2), ("no", 2, 3)))
    assert not vs.repeats("아 그래", _w(("아", 0, 1), ("아", 1, 2), ("그래", 2, 3)))  # one letter: a sound, not a word
    assert not vs.repeats("", TAKE_33) and not vs.repeats(NARIN, [])


def test_each_speakers_line_is_laid_where_the_render_says_it():
    take = _w(("잠깐,", 0.1, 0.5), ("지금", 0.9, 1.1), ("뭐라고?", 1.2, 1.6), ("보고", 2.2, 2.4), ("싶었어.", 2.5, 2.9),
              ("자격을", 3.3, 3.6), ("만드느라", 3.7, 4.1), ("좀", 4.2, 4.3), ("걸렸지만…", 4.4, 4.9), ("우리", 5.3, 5.5),
              ("이제", 5.6, 5.8), ("결혼하자.", 5.9, 6.4))
    beats = [{"id": "N", "text": NARIN}, {"id": "E", "text": EUNHO}]
    laid = vs.pieces(take, beats, HEARD_33, 13.0, 6.6)
    assert [p["beatId"] for p in laid] == ["N", "E"]
    assert laid[0]["start"] == 0.0 and laid[0]["end"] == pytest.approx(1.9)  # halfway between the two lines
    assert laid[0]["at"] == pytest.approx(0.8 - 0.1)  # its first word on the render's first word
    assert laid[1]["at"] == pytest.approx(7.24 - (2.2 - 1.9))  # the second voice where its mouth starts, not 2.5 s early
    words = vs.laid_words(take, laid)
    assert words[0]["start"] == pytest.approx(0.8) and words[3]["start"] == pytest.approx(7.24)


def test_a_line_the_render_is_not_heard_saying_keeps_its_place_after_the_line_before():
    take = _w(("Run", 0.0, 0.4), ("now", 0.5, 0.8), ("Why", 1.4, 1.7), ("not", 1.8, 2.0))
    beats = [{"id": "A", "text": "Run now"}, {"id": "B", "text": "Why not"}]
    laid = vs.pieces(take, beats, _w(("Run", 2.0, 2.4), ("now", 2.5, 2.8)), 8.0, 2.2)
    # As far after the line before as in the take, and never closer than the least silence.
    assert laid[0]["at"] == 2.0 and laid[1]["at"] == pytest.approx(2.0 + 1.1 + vs.PIECE_GAP_S)
    # Heard nowhere at all: from the start, as in the take.
    laid = vs.pieces(take, beats, [], 8.0, 2.2)
    assert laid[0]["at"] == 0.0 and laid[1]["at"] == pytest.approx(1.1 + vs.PIECE_GAP_S)
    # Heard before the line before it has ended (the render's first line said like the second) and again later: the later.
    laid = vs.pieces(take, beats, _w(("Why", 0.1, 0.2), ("not", 0.2, 0.3), ("Run", 2.0, 2.4), ("now", 2.5, 2.8),
                                     ("Why", 6.0, 6.3), ("not", 6.4, 6.6)), 8.0, 2.2)
    assert laid[0]["at"] == pytest.approx(2.0) and laid[1]["at"] == pytest.approx(6.0 - (1.4 - 1.1))
    # Fewer than two lines: nothing to place apart.
    assert vs.pieces(take, beats[:1], [], 8.0, 2.2) is None


def test_a_line_never_starts_over_the_one_before_and_the_last_ends_in_the_clip():
    take = _w(("Run", 0.0, 0.4), ("now", 0.5, 0.8), ("Why", 1.4, 1.7), ("not", 1.8, 2.0))
    beats = [{"id": "A", "text": "Run now"}, {"id": "B", "text": "Why not"}]
    heard = _w(("Run", 1.0, 1.4), ("now", 1.5, 1.8), ("Why", 1.2, 1.3), ("not", 1.3, 1.4), ("Why", 2.0, 2.2), ("not", 2.3, 2.4))
    laid = vs.pieces(take, beats, heard, 8.0, 2.2)
    first_end = laid[0]["at"] + laid[0]["end"] - laid[0]["start"]
    assert laid[1]["at"] >= first_end + vs.PIECE_GAP_S - 1e-9
    # A last line that would run past the clip is moved earlier, never onto the line before it.
    laid = vs.pieces(take, beats, _w(("Run", 0.0, 0.4), ("Why", 5.6, 5.8), ("not", 5.8, 5.9)), 6.0, 2.2)
    assert laid[1]["at"] + (laid[1]["end"] - laid[1]["start"]) <= 6.0 - 0.15 + 1e-9
    laid = vs.pieces(take, beats, _w(("Run", 5.0, 5.4), ("now", 5.5, 5.8)), 6.0, 2.2)
    assert laid[1]["at"] == pytest.approx(laid[0]["at"] + 1.1 + vs.PIECE_GAP_S - 0.15 + 0.15, abs=0.3)
    assert laid[1]["at"] >= laid[0]["at"] + (laid[0]["end"] - laid[0]["start"]) + vs.PIECE_GAP_S - 1e-9


def test_the_mix_cuts_each_line_and_lays_it_at_its_time():
    args = vs.mix_args("take.mp3", [{"start": 0.0, "end": 1.9, "at": 0.7}, {"start": 1.9, "end": 4.4, "at": 6.94}], "out.wav")
    graph = args[args.index("-filter_complex") + 1]
    assert "atrim=start=0.000:end=1.900" in graph and "adelay=700:all=1[p0]" in graph
    assert "atrim=start=1.900:end=4.400" in graph and "adelay=6940:all=1[p1]" in graph
    assert "amix=inputs=2:normalize=0" in graph and args[-1] == "out.wav" and args[args.index("-i") + 1] == "take.mp3"


# --- the take ---------------------------------------------------------------------------------------------------------


def _tts(monkeypatch, transcripts):
    calls = []

    async def synth(text, voice_id, api_key, model_id=None, **kw):
        calls.append(kw.get("seed"))
        return f"mp3-{len(calls)}".encode()

    async def nothing(*a, **k):
        return None

    async def words(audio, *a, **k):
        return transcripts[min(len(calls), len(transcripts)) - 1]

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    for name in ("get_tts_v3_cache", "put_tts_v3_cache", "get_tts_v3_transcript", "put_tts_v3_transcript"):
        monkeypatch.setattr(rc3_lipsync.dialogue_mux, name, nothing)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", words)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_a_take_that_repeats_is_made_again_with_the_next_seed_only_with_the_switch(monkeypatch, on):
    from app.core.rc3_voice_performance import Delivery

    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc4_clip_review_words_enabled", on)
    calls = _tts(monkeypatch, [TAKE_33, TAKE_33[:3]])
    d = Delivery(segments=[], spoken=NARIN, voice_settings=None, seed=41, key="perf:k")
    line = await rc3_lipsync.v3_line("p1", NARIN, "v1", d.key, "k", delivery=d)
    assert calls == ([41, 42] if on else [41])
    assert line.audio == (b"mp3-2" if on else b"mp3-1")


@pytest.mark.asyncio
async def test_a_take_is_made_again_at_most_twice_and_never_without_a_delivery(monkeypatch):
    from app.core.rc3_voice_performance import Delivery

    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc4_clip_review_words_enabled", True)
    calls = _tts(monkeypatch, [TAKE_33])
    d = Delivery(segments=[], spoken=NARIN, voice_settings=None, seed=41, key="perf:k")
    line = await rc3_lipsync.v3_line("p1", NARIN, "v1", d.key, "k", delivery=d)
    assert calls == [41, 42, 43] and line.audio == b"mp3-3"  # the last is used either way
    calls.clear()
    await rc3_lipsync.v3_line("p1", NARIN, "v1", "[shocked]", "k")
    assert calls == [None]  # a tagged line has no seed to change: its text would change instead


# --- the re-voice -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "squeezed"), [(True, False), (True, True), (False, False)])
async def test_a_chained_shot_whose_render_was_refused_lays_each_line_on_its_mouth(lip, monkeypatch, on,  # noqa: F811
                                                                                    squeezed):
    """Word by word onto the mouths first; where that cannot be (a word said far faster than the take), each line in
    one piece where its mouth starts it."""
    take = LineAudio(audio=b"v3", words=_w(("도와줘!", 0.0, 0.8), ("나도", 1.1, 1.5)))
    chained = type(PREPARED)(**{**PREPARED.__dict__, "text": "도와줘! 나도", "line": take,
                                "beats": [{"id": "B2", "text": "도와줘!"}, {"id": "B3", "text": "나도"}]})

    async def chain_mouths(prepared, lines, *a, **kw):
        return chained, [{"speaker": "C_A", "voiceId": "voice-1"}, {"speaker": "C_B", "voiceId": "voice-b"}]

    async def wrong_line(*a):
        return [warp.WRONG_LINE]

    async def download_json(key):
        last = ("나도", 3.0, 3.02) if squeezed else ("나도", 3.0, 3.4)
        return {"attempts": [{"seed_words": _w(("도와줘!", 0.5, 1.2), ("응", 1.5, 1.6), last)}]}

    class Media:
        async def run_ffmpeg(self, args, label):
            mixes.append(args)
            labels.append(label)
            with open(args[-1], "wb") as f:
                f.write(b"wav")

        async def video_duration(self, path):
            return 1.6

    mixes, labels = [], []
    monkeypatch.setattr(handler.rc4_voice_after, "chain_mouths", chain_mouths)
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: ({}, {"lines": []}))
    monkeypatch.setattr(lipsync_dialogue, "check_render", wrong_line)
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", on)
    revoice_env(lip, monkeypatch, done_clip(durationSec=8))
    monkeypatch.setattr(handler, "download_json_object", download_json)
    monkeypatch.setattr(handler, "FfmpegMedia", Media)
    await handler.process_rc3_clip("clip-SH1")
    assert (len(mixes) == 1) is on
    timing = {t["beatId"]: t["startSec"] for t in lip.runs.clips["SH1"]["dialogueTiming"]}
    if on:
        assert lip.fakes.mux_calls[-1]["delay_sec"] == 0.0
        assert timing == {"B2": pytest.approx(0.5, abs=0.06), "B3": pytest.approx(3.0, abs=0.06)}
        assert labels == (["rc4 lines on mouths"] if squeezed else ["rc4 line on mouth"])
    else:
        assert lip.fakes.mux_calls[-1]["delay_sec"] == 0.5
        assert timing["B3"] == pytest.approx(0.5 + 1.1)  # the second voice 1.4 s before its mouth


# --- 3-1: the line said around an added sound and cut off at the end, stretched word by word onto the mouth -------------

LINE_31 = "아니, 왜 남의 집 문 앞에 서 있-"
# The take of 3-1 and what the render said (its real word times, 2026-12-20).
TAKE_31 = _w(("아니,", 0.14, 0.42), ("왜", 0.84, 0.96), ("남의", 1.14, 1.32), ("집", 1.36, 1.44), ("문", 1.58, 1.64),
             ("앞에", 1.78, 1.9), ("서", 1.98, 2.06), ("있-", 2.12, 2.16))
HEARD_31 = _w(("어?", 0.54, 0.58), ("아니,", 2.64, 2.8), ("왜", 2.92, 3.02), ("남의", 3.24, 3.34), ("집", 3.4, 3.46),
              ("문", 3.6, 3.66), ("앞에서", 3.78, 4.0))


def test_the_line_is_found_past_a_sound_before_it_and_a_cut_off_end():
    assert vs.line_run(LINE_31, HEARD_31) == (1, 6)
    assert vs.line_run("Wait, what did you say?", _w(("Huh?", 0.2, 0.4), ("Wait,", 1.0, 1.2), ("what", 1.3, 1.4),
                                                     ("did", 1.45, 1.5), ("you", 1.55, 1.6), ("say?", 1.7, 1.9))) == (1, 5)
    assert vs.line_run(LINE_31, _w(("전혀", 0.1, 0.3), ("다른", 0.4, 0.6), ("말", 0.7, 0.8))) is None
    assert vs.line_run("", HEARD_31) is None and vs.line_run(LINE_31, []) is None


def test_each_take_word_lands_on_the_mouth_that_said_it():
    segments = vs.on_mouth(TAKE_31, LINE_31, HEARD_31)
    assert [s["text"] for s in segments] == ["아니,", "왜", "남의", "집", "문", "앞에 서 있-"]  # run together, and cut off
    laid = vs.warped_words(TAKE_31, segments)
    mouth = {w["text"]: w["start"] for w in HEARD_31}
    for word in ("아니,", "왜", "남의", "집", "문"):
        got = next(w["start"] for w in laid if w["text"] == word)
        assert abs(got - mouth[word]) <= 0.1, (word, got)
    assert next(w["start"] for w in laid if w["text"] == "앞에") == pytest.approx(3.78, abs=0.1)
    assert [w["text"] for w in laid] == [w["text"] for w in TAKE_31]
    assert all(vs.TEMPO_MIN <= s["tempo"] <= vs.TEMPO_MAX for s in segments)
    # Each word is heard inside its piece once the piece is stretched.
    for w in laid[:-1]:
        piece = next(s for s in segments if s["seed_start"] - 1e-6 <= w["start"] <= s["seed_end"] + 1e-6)
        assert w["end"] <= piece["seed_end"] + 1e-6, (w, piece)


def test_a_stammer_the_line_does_not_have_is_left_out():
    """3-6: the render said "무, 무슨 짓이에요?!" for "무슨 짓이에요?!": "무슨" goes on the mouth that says "무슨"."""
    take = _w(("무슨", 0.2, 0.5), ("짓이에요?!", 0.6, 1.2))
    heard = _w(("무,", 2.9, 2.98), ("무슨", 3.12, 3.32), ("짓이에요?!", 3.48, 3.8))
    segments = vs.on_mouth(take, "무슨 짓이에요?!", heard)
    assert len(segments) == 2 and segments[1]["seed_start"] > 3.3
    assert segments[0]["seed_start"] >= 2.9 and segments[0]["seed_end"] <= 3.44


def test_a_line_not_heard_or_stretched_too_far_is_laid_as_before():
    assert vs.on_mouth(TAKE_31, LINE_31, _w(("전혀", 0.1, 0.3), ("다른", 0.4, 0.6))) is None
    assert vs.on_mouth(TAKE_31, LINE_31, []) is None and vs.on_mouth([], LINE_31, HEARD_31) is None
    assert vs.on_mouth([{"text": "아니,", "start": None, "end": 0.4}, *TAKE_31[1:]], LINE_31, HEARD_31) is None
    assert vs.on_mouth(TAKE_31, LINE_31, [{**HEARD_31[1], "start": None}, *HEARD_31[2:]]) is None
    # The whole line squeezed into a tenth of its length: no warp, the take is laid as before.
    squeezed = _w(*[(w["text"], 3.0 + i * 0.02, 3.0 + i * 0.02 + 0.01) for i, w in enumerate(HEARD_31[1:])])
    assert vs.on_mouth(TAKE_31, LINE_31, squeezed) is None


def test_words_only_the_take_said_are_left_out_and_two_speakers_land_on_their_mouths():
    """3-3 (2026-12-20): the take said "지금 뭐라고?" twice even after two retakes; the render said "응." and "허!"
    between the lines. Every word lands on the mouth that said it; one copy of the repeat is played by no piece."""
    segments = vs.on_mouth(TAKE_33 + _w(("보고", 5.33, 5.51), ("싶었어.", 5.69, 6.13)), f"{NARIN} 보고 싶었어.",
                           HEARD_33[:7])
    texts = [s["text"] for s in segments]
    assert texts.count("지금") == 1 and texts.count("뭐라고?") == 1
    laid = vs.warped_words(TAKE_33 + _w(("보고", 5.33, 5.51), ("싶었어.", 5.69, 6.13)), segments)
    assert [w["text"] for w in laid].count("지금") == 1  # the copy no piece plays has no time
    assert next(w["start"] for w in laid if w["text"] == "보고") == pytest.approx(7.24, abs=0.1)
    played = [(s["ref_start"], s["ref_end"]) for s in segments]
    assert sum(1 for a, b in played if a < 2.0 and b > 1.6) + sum(1 for a, b in played if a < 3.5 and b > 3.4) == 1


def test_a_repeat_the_line_itself_has_is_kept():
    take = _w(("아니,", 0.1, 0.4), ("아니,", 0.5, 0.8), ("아니,", 0.9, 1.2), ("싫어.", 1.3, 1.6))
    assert [w["text"] for w in vs.once("아니, 아니, 싫어.", take)] == ["아니,", "아니,", "싫어."]
    assert vs.once("아니, 아니, 싫어.", take)[1] is take[1]  # the first copies are kept


def test_a_word_the_render_skipped_is_played_by_no_piece():
    """The take says "진짜" between two words the render said without it: no piece plays any of it, not even the lead
    or the tail of the words beside it."""
    take = _w(("잠깐,", 0.1, 0.5), ("진짜", 0.55, 1.05), ("지금", 1.1, 1.4))
    segments = vs.on_mouth(take, "잠깐, 진짜 지금", _w(("잠깐,", 1.0, 1.4), ("지금", 2.0, 2.3)))
    assert [s["text"] for s in segments] == ["잠깐,", "지금"]
    assert all(s["ref_end"] <= 0.55 or s["ref_start"] >= 1.05 for s in segments)
    assert [w["text"] for w in vs.warped_words(take, segments)] == ["잠깐,", "지금"]


def test_a_take_word_the_render_said_as_two_words_is_laid_over_both():
    segments = vs.on_mouth(_w(("남의집", 0.2, 0.8), ("문", 0.9, 1.1)), "남의집 문",
                           _w(("남의", 2.0, 2.3), ("집", 2.4, 2.6), ("문", 2.7, 2.9)))
    assert segments[0]["seed_end"] >= 2.6 and segments[1]["seed_start"] >= 2.6


def test_letters_are_paired_by_the_cheapest_alignment():
    assert vs._letters_paired(list("앞에서있"), list("앞에서")) == [0, 1, 2, None]
    assert vs._letters_paired(list("abc"), list("xabc")) == [1, 2, 3]
    assert vs._letters_paired(list("abc"), list("abd")) == [0, 1, 2]


class _WarpMedia:
    def __init__(self):
        self.calls = []

    async def run_ffmpeg(self, args, label):
        self.calls.append((label, args))
        with open(args[-1], "wb") as f:
            f.write(b"WARPED")

    async def video_duration(self, path):
        return 4.0


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_a_refused_single_line_is_re_voiced_onto_its_mouth_only_with_the_switch(lip, monkeypatch, on):  # noqa: F811
    prepared = type(PREPARED)(**{**PREPARED.__dict__, "text": LINE_31, "line": LineAudio(audio=b"v3", words=TAKE_31),
                                 "beats": [{"id": "B2", "text": LINE_31}]})

    async def wrong_line(*a):
        return [warp.WRONG_LINE]

    async def download_json(key):
        return {"attempts": [{"seed_words": HEARD_31}]}

    media = _WarpMedia()
    monkeypatch.setattr(lipsync_dialogue, "check_render", wrong_line)
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", on)
    revoice_env(lip, monkeypatch, done_clip(durationSec=4, lipsyncStatus="fallback", lipsyncFallback="talking"))
    lip.fakes.prepare_result = prepared
    monkeypatch.setattr(handler, "download_json_object", download_json)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: media)
    await handler.process_rc3_clip("clip-SH1")
    call = lip.fakes.mux_calls[-1]
    warps = [args for label, args in media.calls if label == "rc4 line on mouth"]
    timing = lip.runs.clips["SH1"]["dialogueTiming"]
    if on:
        assert len(warps) == 1 and call["take"].audio == b"WARPED" and call["delay_sec"] == 0.0
        assert call.get("tempo", 1.0) == 1.0
        assert timing[0]["startSec"] == pytest.approx(2.64, abs=0.1)  # where the mouth says it
    else:
        assert warps == [] and call["take"].audio == b"v3"
        assert timing[0]["startSec"] < 2.4  # moved earlier and sped up to fit, beside the mouth


# --- 3-7: a word stretched far more than the ones beside it shares an even pace with one (owner, 2026-12-31) -------------

LINE_37 = "이거 놔요! 자꾸 이러면 경찰에 신고할 거예요!"
# What the render said (its real word times), and a take of the length 3-7 shipped with: one word needs 2.09x.
HEARD_37 = _w(("이거", 0.54, 0.7), ("놔요!", 0.8, 1.14), ("자꾸", 1.96, 2.18), ("이러면", 2.22, 2.52),
              ("경찰에", 2.7, 3.0), ("신고할", 3.08, 3.4), ("거예요!", 3.5, 3.8))
TAKE_37 = _w(("이거", 0.10, 0.42), ("놔요!", 0.50, 0.98), ("자꾸", 1.56, 1.90), ("이러면", 1.98, 2.72),
             ("경찰에", 2.78, 3.20), ("신고할", 3.28, 3.66), ("거예요!", 3.72, 4.06))


def _misses_ms(take, segments, heard):
    return [round((w["start"] - m["start"]) * 1000) for w, m in zip(vs.warped_words(take, segments), heard, strict=True)]


def test_one_word_past_the_limit_no_longer_lays_the_whole_line_off_its_mouth():
    word_by_word = warp.seamless_segments(TAKE_37, HEARD_37)
    assert max(s["tempo"] for s in word_by_word) > vs.TEMPO_MAX  # refused before: laid at its own pace, 1.3 s too long
    segments = vs.on_mouth(TAKE_37, LINE_37, HEARD_37)
    assert max(s["tempo"] for s in segments) < 1.6
    misses = _misses_ms(TAKE_37, segments, HEARD_37)
    assert min(misses) >= -90 and max(misses) <= 185, misses
    assert vs.off_mouth(vs.warped_words(TAKE_37, segments), LINE_37, HEARD_37)["pastEndMs"] <= 50


def test_the_same_holds_for_an_english_line():
    line = "Let go! If you keep this up I'll call the police!"
    heard = _w(("Let", 0.5, 0.62), ("go!", 0.66, 0.95), ("If", 1.8, 1.88), ("you", 1.9, 2.0), ("keep", 2.04, 2.2),
               ("this", 2.24, 2.36), ("up", 2.4, 2.5), ("I'll", 2.62, 2.74), ("call", 2.78, 2.98), ("the", 3.0, 3.06),
               ("police!", 3.1, 3.5))
    take = _w(("Let", 0.1, 0.3), ("go!", 0.34, 0.7), ("If", 1.3, 1.4), ("you", 1.42, 1.54), ("keep", 1.58, 2.02),
              ("this", 2.06, 2.2), ("up", 2.24, 2.4), ("I'll", 2.5, 2.66), ("call", 2.7, 2.96), ("the", 2.98, 3.06),
              ("police!", 3.1, 3.6))
    assert max(s["tempo"] for s in warp.seamless_segments(take, heard)) > vs.TEMPO_MAX
    segments = vs.on_mouth(take, line, heard)
    assert all(vs.TEMPO_MIN <= s["tempo"] <= vs.TEMPO_MAX for s in segments)
    misses = _misses_ms(take, segments, heard)
    assert min(misses) >= -90 and max(misses) <= 185, misses


def test_a_line_whose_words_all_fit_is_laid_word_by_word_as_before():
    take = _w(("잠깐,", 0.1, 0.5), ("지금", 0.6, 0.9), ("뭐라고?", 1.0, 1.4))
    heard = _w(("잠깐,", 1.0, 1.35), ("지금", 1.45, 1.75), ("뭐라고?", 1.85, 2.3))
    assert vs.on_mouth(take, "잠깐, 지금 뭐라고?", heard) == warp.seamless_segments(take, heard)
    assert vs.even_segments(take, heard) == warp.seamless_segments(take, heard)


def test_words_are_never_joined_over_a_pause_of_the_mouth_or_a_word_left_out():
    heard = _w(("놔요!", 0.5, 0.7), ("자꾸", 1.5, 1.9))  # 0.8 s of a still mouth between them
    assert vs.on_mouth(_w(("놔요!", 0.1, 0.9), ("자꾸", 1.0, 1.4)), "놔요! 자꾸", heard) is None
    take = _w(("잠깐,", 0.1, 0.9), ("진짜", 0.95, 1.05), ("지금", 1.1, 1.4))
    assert vs.on_mouth(take, "잠깐, 진짜 지금", _w(("잠깐,", 1.0, 1.2), ("지금", 1.3, 1.6))) is None


def test_the_checked_path_uses_the_even_pace_and_still_refuses_another_line():
    pieces = vs.even_segments(TAKE_37, HEARD_37)
    assert max(s["tempo"] for s in pieces) < 1.6 < max(s["tempo"] for s in warp.seamless_segments(TAKE_37, HEARD_37))
    with pytest.raises(ValueError):
        vs.even_segments(TAKE_37, HEARD_37[:5])


def test_a_voice_that_misses_its_mouth_is_measured():
    laid = [{**w, "start": w["start"] + 1.16, "end": w["end"] + 1.16} for w in TAKE_37]  # as 3-7 shipped
    gap = vs.off_mouth(laid, LINE_37, HEARD_37)
    assert gap == {"startMs": 720, "pastEndMs": 1420} and vs.noticeable(gap) is True
    assert vs.off_mouth(laid, "전혀 다른 말", HEARD_37) is None and vs.noticeable(None) is False
    for start, past, seen in ((-90, 0, False), (-91, 0, True), (185, 185, False), (186, 0, True), (0, 186, True),
                              (0, -900, False)):
        assert vs.noticeable({"startMs": start, "pastEndMs": past}) is seen


@pytest.mark.asyncio
async def test_a_re_voiced_clip_says_when_its_voice_misses_the_mouth(lip, monkeypatch):  # noqa: F811
    """A take far too long for its mouth is still laid at its own pace: the clip now says so."""
    long = _w(*[(w["text"], w["start"] * 3, w["end"] * 3) for w in TAKE_31])
    prepared = type(PREPARED)(**{**PREPARED.__dict__, "text": LINE_31, "line": LineAudio(audio=b"v3", words=long),
                                 "beats": [{"id": "B2", "text": LINE_31}]})

    async def wrong_line(*a):
        return [warp.WRONG_LINE]

    async def download_json(key):
        return {"attempts": [{"seed_words": HEARD_31}]}

    async def measured(path):
        return {"duration": 12.0, "lufs": -16.0, "truePeak": -3.0, "silences": []}

    monkeypatch.setattr(lipsync_dialogue, "check_render", wrong_line)
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_audio_qa_enabled", True)
    monkeypatch.setattr(handler.rc3_audio_qa, "run_measure", measured)
    revoice_env(lip, monkeypatch, done_clip(durationSec=12, lipsyncStatus="fallback", lipsyncFallback="talking"))
    lip.fakes.prepare_result = prepared
    monkeypatch.setattr(handler, "download_json_object", download_json)
    monkeypatch.setattr(handler, "FfmpegMedia", _WarpMedia)
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncTiming"]["offMouth"]["pastEndMs"] > 1000
    check = next(c for c in clip["audioQa"]["checks"] if c["kind"] == "mouth")
    assert check["level"] == "warn" and check["value"] > 1


# The take of 3-2 (paid listening test, 2026-12-31): 1.5 s between its two sentences.
TAKE_32 = _w(("약속대로", 0.22, 0.68), ("돌아왔어.", 0.78, 1.36), ("널", 2.82, 2.98), ("내", 3.58, 3.66), ("신부로", 3.76, 4.04), ("맞으려고.", 4.22, 4.56))


def test_a_long_pause_of_the_take_is_not_time_the_line_needs():
    assert vs.sec_without_pauses(TAKE_32) == pytest.approx(4.56 - 0.96 - 0.1, abs=0.01)
    assert vs.sec_without_pauses(_w(("I'm", 0.1, 0.4), ("back.", 0.5, 1.0))) == 1.0 and vs.sec_without_pauses([]) == 0.0
    assert vs.sec_without_pauses([{"text": "a", "end": 3.0}]) == 3.0  # not timed: as it is


def test_a_long_pause_is_cut_to_what_was_counted_for_it():
    laid = vs.shorter_pauses(TAKE_32, 5.0)
    words = vs.laid_words(TAKE_32, laid)
    assert len(laid) == 3 and words[-1]["end"] == pytest.approx(vs.sec_without_pauses(TAKE_32), abs=0.01)
    assert [w["text"] for w in words] == [w["text"] for w in TAKE_32]
    assert all(b["at"] >= a["at"] + a["end"] - a["start"] - 1e-6 for a, b in zip(laid, laid[1:], strict=False))
    for a, b, was in zip(words, words[1:], zip(TAKE_32, TAKE_32[1:], strict=False), strict=False):
        assert b["start"] - a["end"] == pytest.approx(min(was[1]["start"] - was[0]["end"], vs.PAUSE_SEC), abs=0.01)
    late = _w(("I'm", 2.0, 2.4), ("back.", 2.5, 3.0))
    assert vs.laid_words(late, vs.shorter_pauses(late, 3.2))[0]["start"] == pytest.approx(vs.PAUSE_SEC)
    assert vs.shorter_pauses(_w(("I'm", 0.1, 0.4), ("back.", 0.5, 1.0)), 1.1) is None and vs.shorter_pauses([], 1.0) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mouth", [False, True])
@pytest.mark.parametrize("fits", [True, False])
async def test_a_line_laid_in_one_piece_is_heard_to_its_end(lip, monkeypatch, mouth, fits):  # noqa: F811
    # Review 2027-01-01, High: over a closed mouth the take was laid whole, pause and all, and the clip cut its second sentence off.
    words = _w(("I", 0.2, 0.6), ("waited.", 0.7, 1.4), ("You", 5.4, 5.7), ("never", 5.8, 6.4), ("came.", 6.5, 7.0 if fits else 10.5))
    text = "I waited. You never came."
    for name in ("rc4_line_acting_enabled", *(("rc4_mouth_voice_enabled", "rc4_clip_review_words_enabled") if mouth else ())):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler, "FfmpegMedia", _WarpMedia)
    lip.fakes.prepare_result = type(PREPARED)(**{**PREPARED.__dict__, "text": text, "line": LineAudio(audio=b"v3", words=words),
                                                 "beats": [{"id": "B2", "text": text}]})
    revoice_env(lip, monkeypatch, done_clip(durationSec=5, lipsyncStatus="fallback", lipsyncFallback="closed_mouth"))
    out = await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    if fits:
        assert clip["revoice"]["status"] == "done" and 3.0 < clip["dialogueTiming"][-1]["endSec"] <= 5.0
    else:  # never sold as done with words missing
        assert clip["revoice"]["error"]["code"] == "revoice_unavailable" and "line_too_long" in str(out)


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_a_take_with_a_long_pause_is_laid_on_its_finished_clip_only_with_the_switch(monkeypatch, on):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "rc4_line_acting_enabled", on)
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "약속", "speaker": "C_A", "beats": []})
    words = {"now": TAKE_32}

    async def none(*a, **kw):
        return None

    async def choose(*a, **kw):
        return "v1", None

    async def v3_line(*a, **kw):
        return LineAudio(audio=b"v3", words=words["now"])

    async def url(*a, **kw):
        return "https://ref"

    for name, made in {"speaker_gender": none, "choose_voice": choose, "v3_line": v3_line, "reference_url": url,
                       "take_reference_url": url}.items():
        monkeypatch.setattr(rc3_lipsync, name, made)
    kwargs = dict(project_id="p1", plan_doc={}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]}, direction_doc={}, script={},
                  duration_sec=5, tmpdir="/tmp", media=None)
    assert isinstance(await rc3_lipsync.prepare(**kwargs), rc3_lipsync.Skipped)  # not made yet: the old rule
    assert isinstance(await rc3_lipsync.prepare(**kwargs, rendered=True), rc3_lipsync.Prepared if on else rc3_lipsync.Skipped)
    words["now"] = _w(("약속대로", 0.2, 2.4), ("돌아왔어.", 2.5, 4.9))  # words alone do not fit
    assert isinstance(await rc3_lipsync.prepare(**kwargs, rendered=True), rc3_lipsync.Skipped)


@pytest.mark.asyncio
async def test_a_new_voice_does_not_keep_an_earlier_re_voice_s_unchanged_mark(lip, monkeypatch):  # noqa: F811
    async def measured(path):
        return {"duration": 12.0, "lufs": -16.0, "truePeak": -3.0, "silences": []}

    async def passes(params, line, ref_path, raw_path, attempt, report, result, transcribe, media, rng, align):
        result.video_path = raw_path.replace("raw.mp4", "shipped.mp4")
        with open(result.video_path, "wb") as f:
            f.write(b"NEW")
        result.dialogue_timing, result.timing_source = [{"beatId": "B2", "startSec": 0.7, "endSec": 1.6}], "stt"
        return []

    monkeypatch.setattr(lipsync_dialogue, "check_render", passes)
    monkeypatch.setattr(handler.settings, "rc3_voice_delivery_enabled", True)
    monkeypatch.setattr(handler.rc3_audio_qa, "run_measure", measured)
    monkeypatch.setattr(handler, "FfmpegMedia", _WarpMedia)
    lip.fakes.prepare_result = PREPARED
    revoice_env(lip, monkeypatch, done_clip(revoice={"status": "done", "unchanged": True}, lipsyncTake={"digest": "another take"}))
    async def merged(p, r, d, sb, plan_id, shot_id, fields):  # as Firestore's merge: a map keeps what is not written
        clip = lip.runs.clips[shot_id]
        clip.update({k: {**clip[k], **v} if isinstance(v, dict) and isinstance(clip.get(k), dict) else v for k, v in fields.items()})

    monkeypatch.setattr(lip.runs, "upsert_clip", merged)
    await handler.process_rc3_clip("clip-SH1")
    assert lip.runs.clips["SH1"]["revoice"]["unchanged"] is False

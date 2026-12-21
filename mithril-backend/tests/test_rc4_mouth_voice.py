"""Owner review 2026-12-20 (app/core/rc4_mouth_voice.py): every mouth in the picture speaks with its approved voice, on its
own mouth's timing. Word times below are the real ones heard in 사방신 ep.1's clips (3-1, 3-6, 3-7, 3-8); the rules are
checked on English lines too, since none of them reads a story or a language."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import lipsync_warp as warp
from app.core import rc3_dialogue
from app.core import rc4_first_frame_voice as core
from app.core import rc4_mouth_voice as mv
from app.workers.handlers import lipsync_dialogue, rc4_voice_after
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio
from tests.test_audio_v5 import done_clip, revoice_env
from tests.test_rc3_clip_handler import env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, lip  # noqa: F401
from tests.test_rc4_cc13_first_frame_voice import voices


def _w(*spans):
    return [{"text": t, "start": a, "end": b} for t, a, b in spans]


# 3-7 as heard (Narin): the warp was refused for two fast words (1.53x, 1.89x) though every word met its mouth.
SEED_37 = _w(("이거", 0.54, 0.7), ("놔요!", 0.8, 1.14), ("자꾸", 1.96, 2.18), ("이러면", 2.22, 2.52),
             ("경찰에", 2.7, 3.0), ("신고할", 3.08, 3.4), ("거예요!", 3.5, 3.8))
TEMPOS_37 = [0.9759, 1.5263, 0.9551, 1.8889, 0.9765, 1.0, 1.4828]
ERRORS_37 = [-20, -20, 20, 0, 0, -40, -40]


def _segments(tempos):
    return [{"tempo": t} for t in tempos]


def _shipped(seed, errors_ms):
    return [{**w, "start": w["start"] + e / 1000} for w, e in zip(seed, errors_ms, strict=True)]


# --- the switch ------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default():
    assert Settings.model_fields["rc4_mouth_voice_enabled"].default is False
    assert mv.enabled(Settings()) is False


# --- a warp past the strict check -------------------------------------------------------------------------------------


def test_a_warp_refused_for_fast_words_that_still_meets_the_mouths_is_laid():
    reasons = [warp.STRETCH_OUT_OF_RANGE]
    assert mv.relaxed(reasons, _segments(TEMPOS_37), _shipped(SEED_37, ERRORS_37), SEED_37) is True
    # 3-8: every tempo in range, one word 100 ms early.
    assert mv.relaxed([warp.SYNC_OVER_LIMIT], _segments([1.0] * 7), _shipped(SEED_37, [-100, 0, 0, 0, 0, 0, 0]),
                      SEED_37) is True


def test_the_relaxed_limits_hold_at_their_edges():
    seg = _segments([1.0] * 7)
    for errors, ok in (([-120] + [0] * 6, True), ([-121] + [0] * 6, False), ([200] + [0] * 6, True),
                       ([201] + [0] * 6, False)):
        assert mv.relaxed([warp.SYNC_OVER_LIMIT], seg, _shipped(SEED_37, errors), SEED_37) is ok
    for tempo, ok in ((0.5, True), (0.49, False), (2.0, True), (2.01, False)):
        assert mv.relaxed([warp.STRETCH_OUT_OF_RANGE], _segments([tempo] + [1.0] * 6), SEED_37, SEED_37) is ok


def test_a_wrong_line_or_broken_stream_or_a_word_count_that_differs_is_never_relaxed():
    seg = _segments([1.0] * 7)
    assert mv.relaxed([warp.WRONG_LINE], seg, SEED_37, SEED_37) is False
    assert mv.relaxed([warp.STRETCH_OUT_OF_RANGE, warp.STREAM_TIMESTAMPS], seg, SEED_37, SEED_37) is False
    assert mv.relaxed([warp.SYNC_OVER_LIMIT], seg, SEED_37[:5], SEED_37) is False
    assert mv.relaxed([], seg, SEED_37, SEED_37) is False
    assert mv.relaxed([warp.SYNC_OVER_LIMIT], [], SEED_37, SEED_37) is False


# --- where an unwarped line starts ------------------------------------------------------------------------------------


def test_the_line_starts_where_its_mouth_says_it_not_at_the_renders_first_sound():
    # 3-1: the render says "어?" at 0.54 s, then the line from 2.64 s, without its cut-off end ("서 있-").
    heard = _w(("어?", 0.54, 0.58), ("아니,", 2.64, 2.8), ("왜", 2.92, 3.02), ("남의", 3.24, 3.34), ("집", 3.4, 3.46),
               ("문", 3.6, 3.66), ("앞에서", 3.78, 4.0))
    assert mv.line_onset("아니, 왜 남의 집 문 앞에 서 있-", heard) == 2.64
    english = _w(("Huh?", 0.4, 0.6), ("Wait,", 2.1, 2.4), ("don't", 2.5, 2.7), ("go.", 2.8, 3.0))
    assert mv.line_onset("Wait, don't go!", english) == 2.1
    assert mv.line_onset("Wait, don't go!", _w(("Hello", 0.3, 0.6), ("there", 0.7, 0.9))) is None
    assert mv.line_onset("", english) is None and mv.line_onset("Wait", []) is None


def test_a_line_that_would_run_past_the_clip_is_moved_earlier_then_sped_up():
    # 3-6: a 1.62 s line laid at 3.3 s in a 4 s clip lost its end.
    assert mv.fit(3.3, 1.62, 4.0) == (round(3.85 - 1.62 / 1.35, 3), mv.FIT_SPEEDUP_MAX)  # sped up, then earlier
    assert mv.fit(2.64, 2.02, 4.0) == (round(3.85 - 2.02 / 1.35, 3), mv.FIT_SPEEDUP_MAX)  # 3-1: 0.29 s early, not 1 s
    assert mv.fit(2.5, 1.6, 4.0) == (2.5, round(1.6 / 1.35, 4))  # a little faster keeps it on the mouth
    assert mv.fit(1.0, 2.0, 4.0) == (1.0, 1.0)  # it fits: nothing moves
    assert mv.fit(0.5, 4.5, 4.0) == (0.5, round(4.5 / 3.35, 4))
    assert mv.fit(0.5, 5.0, 4.0) == (round(3.85 - 5.0 / 1.35, 3), mv.FIT_SPEEDUP_MAX)
    assert mv.fit(0.5, 9.0, 4.0) == (0.0, mv.FIT_SPEEDUP_MAX)
    assert mv.fit(2.0, 0.0, 4.0) == (2.0, 1.0)
    assert mv.fit(3.9, 1.0, 4.0) == (round(3.85 - 1.0 / 1.35, 3), mv.FIT_SPEEDUP_MAX)  # heard after the clip's tail


# --- two speakers in the picture --------------------------------------------------------------------------------------


def _line(speaker, *, on=True, delivery="spoken", voiceable=True):
    return {"lineId": f"B-{speaker}", "speaker": speaker, "onScreen": on, "delivery": delivery, "voiceable": voiceable,
            "text": "t", "shotId": "SH1"}


def test_only_shots_whose_every_line_is_a_visible_mouth_of_two_speakers_or_more_are_chained():
    assert mv.chained([_line("C_A"), _line("C_B")]) is True
    assert mv.chained([_line("C_A"), _line("C_B"), _line("C_A")]) is True
    assert mv.chained([_line("C_A"), _line("C_A")]) is False  # one speaker: the ordinary path
    assert mv.chained([_line("C_A")]) is False
    assert mv.chained([_line("C_A"), _line("C_B", on=False)]) is False
    assert mv.chained([_line("C_A"), _line("C_B", delivery=rc3_dialogue.VOICEOVER)]) is False
    assert mv.chained([_line("C_A"), _line(None, voiceable=False)]) is False


def test_takes_are_chained_in_order_with_a_pause_between():
    offsets, words = mv.chain([(1.2, _w(("Hey", 0.1, 0.4))), (0.8, _w(("너", 0.05, 0.3), ("뭐야", 0.35, 0.7)))])
    assert offsets == [0.0, 1.5]
    assert words == _w(("Hey", 0.1, 0.4), ("너", 1.55, 1.8), ("뭐야", 1.85, 2.2))
    args = mv.chain_args(["a.mp3", "b.mp3"], offsets, "out.wav")
    graph = args[args.index("-filter_complex") + 1]
    assert "adelay=0:all=1[t0]" in graph and "adelay=1500:all=1[t1]" in graph and "amix=inputs=2" in graph
    assert args[-1] == "out.wav" and mv.tempo_args("l.mp3", 1.2, "o.wav")[-2] == "atempo=1.2000"


class _Media:
    def __init__(self):
        self.ffmpeg = []

    async def video_duration(self, path):
        return 1.0

    async def run_ffmpeg(self, args, label):
        self.ffmpeg.append(args)
        with open(args[-1], "wb") as f:
            f.write(b"CHAINED")


@pytest.mark.asyncio
async def test_chain_mouths_voices_every_speaker_and_chains_their_takes(monkeypatch, tmp_path):
    lines = {"lines": [_line("C_A"), {**_line("C_B"), "text": "나도"}], "main": [0], "layers": [1]}
    voiced = []

    async def voice_layer(project_id, line, direction_doc, plan_job, **kw):
        voiced.append(line["speaker"])
        return {"audio": b"b", "words": _w(("나도", 0.1, 0.5)), "voiceId": "voice-b"}

    monkeypatch.setattr(rc4_voice_after.rc3_lipsync, "voice_layer", voice_layer)
    media = _Media()
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_mouth_voice_enabled", False)
    assert await rc4_voice_after.chain_mouths(PREPARED, lines, "p", {}, {}, str(tmp_path), media) is None
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_mouth_voice_enabled", True)
    prepared, mouth_voices = await rc4_voice_after.chain_mouths(PREPARED, lines, "p", {}, {}, str(tmp_path), media)
    assert voiced == ["C_B"] and prepared.text == "도와줘! 나도" and prepared.extras == []
    assert prepared.beats == [{"id": "B2", "text": "도와줘!"}, {"id": "B-C_B", "text": "나도"}]
    assert prepared.line.audio == b"CHAINED"
    assert prepared.line.words == _w(("도와줘!", 0.0, 1.0), ("나도", 1.4, 1.8))
    assert mouth_voices == [{"speaker": "C_A", "voiceId": "voice-1"}, {"speaker": "C_B", "voiceId": "voice-b"}]
    # One speaker alone, or a take without word times: nothing is chained.
    alone = {"lines": [_line("C_A"), _line("C_A")], "main": [0, 1], "layers": []}
    assert await rc4_voice_after.chain_mouths(PREPARED, alone, "p", {}, {}, str(tmp_path), media) is None

    async def no_words(*a, **kw):
        return {"audio": b"b", "words": [], "voiceId": "voice-b"}

    monkeypatch.setattr(rc4_voice_after.rc3_lipsync, "voice_layer", no_words)
    assert await rc4_voice_after.chain_mouths(PREPARED, lines, "p", {}, {}, str(tmp_path), media) is None


@pytest.mark.asyncio
async def test_the_plan_promises_a_voice_to_every_mouth_instead_of_keeping_the_video_models(monkeypatch):
    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "el")
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_revoice_layers_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_dialogue_director_enabled", True)
    voices(monkeypatch)
    lines = {"lines": [_line("C_A"), _line("C_B")], "main": [0], "layers": [1]}
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: ({"text": "t", "speaker": "C_A", "beats": []},
                                                                       lines))
    spoken = [{"speaker": "C_A"}, {"speaker": "C_B"}]
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", False)
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, spoken, voice_identity=False)
    assert (mark["status"], mark["why"]) == (core.UNAVAILABLE, core.LAYERED_LINES)
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", True)
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, spoken, voice_identity=False)
    assert mark["status"] == core.NEEDED and [v["speaker"] for v in mark["voices"]] == ["C_A", "C_B"]


# --- the re-voice -----------------------------------------------------------------------------------------------------


def _old_report(monkeypatch, words):
    async def download_json(key):
        return {"attempts": [{"seed_words": words}]}

    monkeypatch.setattr(handler, "download_json_object", download_json)


async def _wrong_line(*a):
    return [warp.WRONG_LINE]


@pytest.mark.asyncio
async def test_an_unwarped_line_is_laid_on_its_mouth_and_inside_the_clip(lip, monkeypatch):  # noqa: F811
    heard = _w(("어?", 0.5, 0.6), ("도와줘!", 2.6, 3.4))
    monkeypatch.setattr(lipsync_dialogue, "check_render", _wrong_line)
    # Too long to end in a 3 s clip from 2.6 s: sped up first (1.35x), then only as much earlier as it must.
    for on, clip_sec, delay, tempo in ((False, 8, 0.5, 1.0), (True, 8, 2.6, 1.0), (True, 3, round(2.85 - 1.0 / 1.35, 3), 1.35)):
        monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", on)
        revoice_env(lip, monkeypatch, done_clip(durationSec=clip_sec))
        _old_report(monkeypatch, heard)
        await handler.process_rc3_clip("clip-SH1")
        assert lip.fakes.mux_calls[-1]["delay_sec"] == delay
        assert lip.fakes.mux_calls[-1].get("tempo", 1.0) == tempo
        assert lip.runs.clips["SH1"]["dialogueTiming"][0]["startSec"] == pytest.approx(delay)
    # A take longer than the clip is played faster, and its times say so.
    lip.fakes.prepare_result = type(PREPARED)(**{**PREPARED.__dict__, "line": LineAudio(
        audio=b"v3", words=_w(("도와줘!", 0.0, 4.0)))})
    revoice_env(lip, monkeypatch, done_clip(durationSec=3))
    _old_report(monkeypatch, heard)
    await handler.process_rc3_clip("clip-SH1")
    call = lip.fakes.mux_calls[-1]
    assert (call["delay_sec"], call["tempo"]) == (0.0, mv.FIT_SPEEDUP_MAX)
    assert lip.runs.clips["SH1"]["dialogueTiming"][0]["endSec"] == pytest.approx(4.0 / mv.FIT_SPEEDUP_MAX, abs=1e-3)


@pytest.mark.asyncio
async def test_a_clip_that_shipped_talking_is_matched_to_its_mouths_on_a_re_voice(lip, monkeypatch):  # noqa: F811
    seen = []

    async def check_render(params, line, *a):
        seen.append(params.relaxed)
        return [warp.WRONG_LINE]

    monkeypatch.setattr(lipsync_dialogue, "check_render", check_render)
    for on, matched in ((False, []), (True, [True])):
        seen.clear()
        monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", on)
        revoice_env(lip, monkeypatch, done_clip(lipsyncStatus="fallback", lipsyncFallback="talking"))
        await handler.process_rc3_clip("clip-SH1")
        assert seen == matched


@pytest.mark.asyncio
async def test_a_chained_shot_ships_every_speakers_voice(lip, monkeypatch):  # noqa: F811
    chained = type(PREPARED)(**{**PREPARED.__dict__, "text": "도와줘! 나도",
                                "beats": [{"id": "B2", "text": "도와줘!"}, {"id": "B3", "text": "나도"}]})
    both = [{"speaker": "C_A", "voiceId": "voice-1"}, {"speaker": "C_B", "voiceId": "voice-b"}]
    lines_seen = []

    async def chain_mouths(prepared, lines, *a, **kw):
        lines_seen.append(lines)
        return chained, both

    async def check_render(params, line, ref_path, raw_path, attempt, report, result, *a):
        assert params.spoken_text == "도와줘! 나도"
        shipped = raw_path.replace("raw.mp4", "shipped.mp4")
        with open(shipped, "wb") as f:
            f.write(b"NEW")
        result.video_path, result.dialogue_timing, result.timing_source = shipped, [], "alignment"
        return []

    monkeypatch.setattr(handler.rc4_voice_after, "chain_mouths", chain_mouths)
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: ({}, {"lines": []}))
    monkeypatch.setattr(lipsync_dialogue, "check_render", check_render)
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", True)
    revoice_env(lip, monkeypatch, done_clip())
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncStatus"] == "applied" and clip["lipsyncVoices"] == both and lines_seen == [{"lines": []}]
    monkeypatch.setattr(handler.settings, "rc4_mouth_voice_enabled", False)
    revoice_env(lip, monkeypatch, done_clip())
    await handler.process_rc3_clip("clip-SH1")
    assert "lipsyncVoices" not in lip.runs.clips["SH1"] and len(lines_seen) == 1


def test_the_lip_match_params_carry_the_switch(monkeypatch, tmp_path):
    from app.workers.handlers import rc3_lipsync

    for on in (False, True):
        monkeypatch.setattr(rc3_lipsync.get_settings(), "rc4_mouth_voice_enabled", on)
        assert rc3_lipsync.params_for(PREPARED, str(tmp_path), "SH1").relaxed is on


# --- the attempt check itself -----------------------------------------------------------------------------------------


class _CheckMedia:
    async def extract_wav(self, media_path, wav_path):
        with open(wav_path, "wb") as f:
            f.write(b"wav")

    async def video_duration(self, path):
        return 4.0

    async def run_ffmpeg(self, args, label):
        with open(args[-1], "wb") as f:
            f.write(b"x")

    async def audio_stream(self, path):
        return {"start_time": 0.0, "duration": 4.0, "video_duration": 4.0}


@pytest.mark.asyncio
async def test_the_attempt_ships_a_relaxed_warp_only_with_the_switch(tmp_path):
    ref = _w(("Let", 0.0, 0.2), ("go", 0.25, 0.7))
    seed = _w(("Let", 1.0, 1.2), ("go", 1.25, 1.45))  # "go" has to be played 2.0x faster than its take

    async def transcribe(audio, name):
        return seed

    for relaxed, reasons in ((False, [warp.STRETCH_OUT_OF_RANGE]), (True, [])):
        params = lipsync_dialogue.LipsyncParams(spoken_text="Let go", tmpdir=str(tmp_path), relaxed=relaxed,
                                                beats=[{"id": "B1", "text": "Let go"}])
        report: dict = {}
        result = lipsync_dialogue.LipsyncResult(status="fallback", video_path=None, raw_video_path=None)
        out = await lipsync_dialogue.check_render(params, LineAudio(audio=b"a", words=ref), tmp_path / "r.mp3",
                                                  str(tmp_path / "raw.mp4"), 1, report, result, transcribe,
                                                  _CheckMedia(), lambda: 0.0)
        assert out == reasons
        assert (result.video_path is not None) is relaxed
        assert report.get("relaxed") == ([warp.STRETCH_OUT_OF_RANGE] if relaxed else None)

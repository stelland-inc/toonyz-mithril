"""Owner review of the demo film, 2027-01-01: at 25-30 s (1-4) a shout after somebody who vanishes was quiet, came without its
breath and before its moment; at 35-38 s (3-1) a line was cut into five paces and played too fast. All behind
``rc4_line_acting_enabled`` / ``rc4_final_mix_enabled``. Word times are the real ones of 3-1. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc3_audio_qa
from app.core import rc4_final_mix as mix
from app.core import rc4_line_acting as la
from app.core import rc4_voice_sync as vs
from app.workers.handlers import rc3_clip_generation as clips
from app.workers.handlers import rc3_cut_generation, rc3_lipsync
from tests.test_audio_v6 import wire_layers
from tests.test_rc3_cut_handler import env  # noqa: F401
from tests.test_rc4_final_mix import _cut, heard
from tests.test_rc4_line_acting import _doc, _said

pytestmark = pytest.mark.rc4_audio


def _w(*spans):
    return [{"text": t, "start": a, "end": b} for t, a, b in spans]


# --- one pace -------------------------------------------------------------------------------------------------------------

LINE_31 = "아니, 왜 남의 집 문 앞에 서 있-"
TAKE_31 = _w(("아니,", 0.26, 0.52), ("왜", 0.8, 0.9), ("남의", 1.06, 1.24), ("집", 1.3, 1.38), ("문", 1.52, 1.58), ("앞에", 1.72, 1.82),
             ("서", 1.88, 1.98), ("있-", 2.04, 2.08))
HEARD_31 = _w(("어?", 0.54, 0.58), ("아니,", 2.64, 2.8), ("왜", 2.92, 3.02), ("남의", 3.24, 3.34), ("집", 3.4, 3.46), ("문", 3.6, 3.66),
              ("앞에서...", 3.78, 4.0))


def test_a_line_said_in_one_breath_keeps_one_pace():
    before, after = vs.on_mouth(TAKE_31, LINE_31, HEARD_31), vs.on_mouth(TAKE_31, LINE_31, HEARD_31, even=True)
    assert len(before) == 5 and max(s["tempo"] for s in before) / min(s["tempo"] for s in before) > 1.35
    assert len(after) == 1
    starts = [w["start"] - m["start"] for w, m in zip(vs.warped_words(TAKE_31, after), HEARD_31[1:], strict=False)]
    assert -vs.FINISHED[0] <= min(starts) and max(starts) <= vs.FINISHED[1]


def test_an_even_pace_never_joins_two_phrases_nor_goes_further_from_the_mouth_than_is_accepted():
    take = _w(("Let", 0.1, 0.3), ("go!", 0.34, 0.7), ("If", 1.7, 1.8), ("you", 1.82, 2.1))
    mouth = _w(("Let", 0.5, 0.62), ("go!", 0.66, 0.95), ("If", 1.8, 1.9), ("you", 1.92, 2.2))
    first, *rest = vs.even_segments(take, mouth, even=True)
    assert first["seed_end"] < 1.6 <= rest[0]["seed_start"]  # 0.85 s of a still mouth lies between them
    slow_then_fast = _w(("One", 0.0, 0.4), ("two", 0.4, 1.6), ("three", 1.6, 2.0))
    mouth = _w(("One", 0.0, 0.8), ("two", 0.8, 1.6), ("three", 1.6, 2.4))
    laid = vs.even_segments(slow_then_fast, mouth, even=True)
    late = [w["start"] - m["start"] for w, m in zip(vs.warped_words(slow_then_fast, laid), mouth, strict=True)]
    assert len(laid) > 1 and -vs.CHECKED[0] - 0.001 <= min(late) and max(late) <= vs.CHECKED[1] + 0.001


def test_a_line_played_too_fast_is_reported():
    fast = vs.pace(vs.on_mouth(TAKE_31, LINE_31, HEARD_31, even=True, clip_sec=4.0))
    assert fast["tooFast"] and fast["tempo"] > vs.TOO_FAST
    check = rc3_audio_qa.pace_check(fast)
    assert check["level"] == "warn" and "longer" in check["action"]
    assert rc3_audio_qa.pace_check(vs.pace([{"seed_start": 0, "seed_end": 1, "ref_start": 0, "ref_end": 1.1}]))["level"] == "ok"
    assert vs.pace([]) is None and vs.pace(None) is None


# --- the breath and the shout ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("note", "gasps"), [
    ("두 눈을 크게 뜨고 숨을 짧게 들이켜며 오른쪽을 응시한다.", True), ("뜻밖의 말에 두 눈을 크게 뜨고 숨을 들이켠다.", True),
    ("숨을 헉 들이마신다.", True), ("화면 밖에서 짧고 날카롭게 숨을 들이켠다.", True),
    ("Takes a sharp breath in.", True), ("Gasps and steps back.", True), ("With a startled little inhale she turns.", True),
    ("한 박자 숨을 고른 뒤 말한다.", False), ("깊게 숨을 들이마신다.", False), ("기가 막혀 헛숨을 들이켠다.", False),
    ("서서히 숨을 들이쉬며 시선을 내린다.", False), ("Breathes in slowly.", False), ("숨을 삼키며 입을 다문다.", False),
    ("Turns without a gasp.", False),
    # Independent review, 2027-01-01: somebody else's, after the line, deep, or held back.
    ("지훈이 숨을 짧게 들이켜는 것을 보고 말한다.", False), ("상대가 헉 하고 놀라자 웃으며 말한다.", False), ("Hears her gasp and turns.", False),
    ("As Minho gasps, she says it flatly.", False), ("Ignores the crowd's gasps and speaks calmly.", False),
    ("소리친 뒤 숨을 짧게 들이켠다.", False), ("Shouts, then gasps for air.", False), ("짧게 고개를 끄덕이고 깊게 숨을 들이쉰다.", False),
    ("급히 멈춰 서서 천천히 숨을 들이쉰다.", False), ("a short, slow inhale", False), ("Stifles a gasp.", False),
    ("숨을 날카롭게 들이켠다.", True), ("순간적으로 숨을 들이켠다.", True), ("'헉' 하고 숨을 들이마신다.", True), ("Inhale sharply, then shout.", True),
    ("Takes a sharp breath and shouts.", True), ("Draws a sharp breath.", True), ("Sucks in a breath.", True),
    ("Catches her breath in shock.", True), ("Breathes in sharply.", True)])
def test_a_sharp_breath_is_told_from_a_slow_one(note, gasps):
    assert la.gasps_before(_shot(("P1", "B1", note)), "B1", "P1") is gasps


def _shot(*acting, beats=("B1", "B2", "B3")):
    return _doc(acting, beats)["direction"]["shots"][0]


def test_the_breath_is_the_speakers_own_and_right_before_the_line():
    breath, shout = "숨을 짧게 들이켜며 바라본다.", "다급하게 소리친다."
    assert la.gasps_before(_shot(("P1", "B1", breath), ("P1", "B2", shout)), "B2", "P1")
    assert not la.gasps_before(_shot(("P2", "B1", breath), ("P1", "B2", shout)), "B2", "P1")
    # Somebody spoke in between: that breath was before their line.
    assert not la.gasps_before(_shot(("P1", "B1", breath), ("P2", "B2", "조용히 말한다."), ("P1", "B3", shout)), "B3", "P1")
    assert not la.gasps_before(_shot(("P1", "B1", breath)), "B9", "P1") and not la.gasps_before(None, "B1", "P1")


def test_a_line_with_a_silent_note_ends_the_breath_before_it():
    doc = _doc((("P1", "B1", "숨을 짧게 들이켠다."), ("P1", "B2", "고개를 든다."), ("P1", "B3", "다급하게 소리친다.")), ("B1", "B2", "B3"))
    said = _said(doc, [{"id": "B2", "text": "너 누구야?"}, {"id": "B3", "text": "거기 서!"}])
    assert said.spoken.startswith("[gasps]") and said.spoken.count("[gasps]") == 1


def test_a_joyful_or_determined_shout_keeps_its_feeling():
    for nuance, word in (("smile.joyful", "happy"), ("social.determination", "determined"), ("cognition.confusion", None)):
        said = _said(_doc((("P1", "B1", "크게 소리친다."),), nuance=nuance), [{"id": "B1", "text": "우리가 이겼어!"}])
        assert "[shouting]" in said.spoken and (word in said.spoken if word else "confused" not in said.spoken), said.spoken


def test_a_synced_line_keeps_the_breath_before_it():
    take = _w(("야!", 0.95, 1.2), ("가지마.", 1.3, 1.8))
    mouth = _w(("야!", 2.0, 2.25), ("가지마.", 2.35, 2.85))
    breath, line, last = vs.even_segments(take, mouth, even=True)
    assert breath["breath"] and breath["ref_start"] < 0.1 and breath["tempo"] == 1.0
    assert breath["seed_end"] - vs.warp.XFADE_S == pytest.approx(line["seed_start"]) and line["fade_in"] and breath["fade_out"]
    assert [w["start"] for w in vs.warped_words(take, [breath, line, last])] == pytest.approx([2.0, 2.35], abs=0.02)
    assert vs.pace([breath, line, last])["tempo"] == pytest.approx(1.0, abs=0.02)
    assert len(vs.even_segments(take, mouth)) == 2 and not any(s.get("breath") for s in vs.even_segments(take, mouth))
    early = _w(("야!", 0.3, 0.55), ("가지마.", 0.65, 1.15))
    assert vs.even_segments(take, early, even=True)[0]["seed_start"] >= 0  # no more than the clip has room for
    twice = _w(("야!", 0.5, 0.7), ("야!", 0.95, 1.2), ("가지마.", 1.3, 1.8))
    found = vs.on_mouth(twice, "야! 가지마.", mouth, even=True)
    assert all(not (s["ref_start"] < 0.69 and s.get("breath")) for s in found)  # never a word that is left out


def test_the_breath_goes_out_once_before_the_shout():
    lines = [{"id": "B2", "text": "야! 가지마. 지금 그 말이 무슨 뜻이야?!"}]
    puzzled = [{"at": 0.0, "nuance": "cognition.confusion"}]
    said = _said(_doc((("P1", "B1", "숨을 짧게 들이켜며 바라본다."), ("P1", "B2", "다급하게 소리친다.")), nuance_path=puzzled), lines)
    assert said.spoken.startswith("[gasps][urgent][shouting]") and said.spoken.count("[gasps]") == 1
    assert "confused" not in said.spoken  # nobody shouts with a puzzled face
    plain = _said(_doc((("P1", "B2", "다급하게 소리친다."),)), lines)
    assert "[gasps]" not in plain.spoken and plain.spoken.startswith("[urgent][shouting]")


def test_a_first_sentence_of_one_letter_is_said_in_one_breath_with_the_next():
    assert la.segments_of("야! 가지마. 무슨 뜻이야?!", True) == ["야! 가지마.", "무슨 뜻이야?!"]
    assert la.segments_of("이거 놔요! 신고할 거예요!", True) == ["이거 놔요!", "신고할 거예요!"]


# --- its moment -----------------------------------------------------------------------------------------------------------


def test_an_unseen_speakers_line_waits_for_what_is_done_before_it():
    doc = _doc((("P1", "B1", "숨을 짧게 들이켠다."), ("P2", "B2", "빛 속으로 흐려진다."), ("P1", "B3", "다급하게 소리친다."),
                ("P1", "B4", "손을 뻗어 허공을 움켜쥔다.")), ("B1", "B2", "B3", "B4"))
    line = [{"lineId": "B3", "shotId": "SH1"}]
    assert la.moments(doc, line) == [0.5]  # two of its four beats are over
    how = {"anchor": 0.3, "first_gap": 0.0, "clip_sec": 6.0, "pause": 0.3, "overlap": 0.15}
    assert rc3_lipsync.layer_plan(line, [2.9], **how)[0] == [0.3]
    (start,), _ = rc3_lipsync.layer_plan(line, [1.8], **how, moments=[0.5], leads=[0.6])
    assert start == pytest.approx(2.4)  # her breath is before the moment, her first word at it
    # 1-4 as it was made: the boy's face is gone at 2.8 s, and the line still ends inside the clip.
    (start,), _ = rc3_lipsync.layer_plan(line, [3.56], **how, moments=[0.5], leads=[0.6])
    assert start + 0.6 == pytest.approx(2.84) and start + 3.56 <= 5.9


def test_a_line_that_ends_its_shot_still_fits_and_lines_keep_their_order():
    how = {"anchor": 0.3, "first_gap": 0.0, "clip_sec": 6.0, "pause": 0.3, "overlap": 0.15}
    for lengths in ([2.9], [1.1, 1.3], [0.7, 0.9, 1.7], [5.6]):
        lines = [{"lineId": f"B{i}"} for i in range(len(lengths))]
        starts, reasons = rc3_lipsync.layer_plan(lines, lengths, **how, moments=[1.0] * len(lengths))
        assert reasons == [""] * len(lengths) and starts == sorted(starts) and starts[-1] + lengths[-1] <= 5.9
    assert rc3_lipsync.layer_plan([{"lineId": "B1"}], [5.7], **how, moments=[1.0])[1] == ["does_not_fit"]


def test_no_moment_is_made_up():
    assert la.moments(_doc((("P1", "B1", "조용히 말한다."), ("P1", "B2", "소리친다."))), [{"lineId": "B2", "shotId": "SH1"}]) is None
    assert la.moments(_doc((("P1", "B1", "문을 연다."),)), [{"lineId": "B9", "shotId": "SH1"}]) is None
    assert la.moments(_doc(), [{"lineId": "B1", "shotId": "SH1"}, {"lineId": "B1", "shotId": "SH2"}]) is None
    assert la.moments(None, [{"lineId": "B1", "shotId": "SH1"}]) is None


# --- how loud -------------------------------------------------------------------------------------------------------------


def test_a_shout_is_louder_than_a_whisper_however_the_voice_model_played_them():
    levels = [-10.6, -11.6, -16.0]  # the shout of 1-4, Eunho's whisper of 3-3, an ordinary line
    said = [x + g for x, g in zip(levels, mix.line_gains(levels, -16.0, ["shout", "whisper", "normal"]), strict=True)]
    assert said[0] - said[1] >= 6 and said[1] < said[2] < said[0] <= -16.0 + mix.PLAYED_MAX
    assert mix.line_gains(levels, -16.0, [None] * 3) == mix.line_gains(levels, -16.0)


def test_each_line_of_a_clip_keeps_its_own_loudness_when_one_is_cut_out():
    parts = [(1, -40), (3, -16), (5, -40), (8, -16), (10, -40)]
    clip = heard(parts, [(5.0, 8.0), (1.0, 3.0)])
    clip = type(clip)(clip.rows, clip.kept, clip.lines, ("shout", "whisper"))
    _, (said,) = mix.clip_steps([clip], -16.0)
    assert [x["gainDb"] for x in said] == [mix.ASKED["whisper"], mix.ASKED["shout"]]
    late = type(clip)(clip.rows, (4.0, 10.0), clip.lines, ("shout", "whisper"))
    assert [x["gainDb"] for x in mix.clip_steps([late], -16.0)[1][0]] == [mix.ASKED["shout"]]


def test_how_loud_a_line_is_comes_from_the_person_then_its_note_then_the_staging():
    doc = _doc((("P1", "B1", "다급하게 소리친다."), ("P2", "B2", "귓가에 속삭인다."), ("P1", "B3", "문을 연다."),
                ("P2", "B4", "크게 소리치다가 조용히 속삭인다.")), ("B1", "B2", "B3", "B4"))
    shot = doc["direction"]["shots"][0]
    asked = [la.asked_loudness(doc, shot, b, who) for b, who in (("B1", "P1"), ("B2", "P2"), ("B3", "P1"), ("B4", "P2"))]
    assert asked == ["shout", "whisper", "loud", None]  # the staging has them all loud; the last goes from one to the other
    assert la.asked_loudness(doc, shot, "B1", "P1", "whisper") == "whisper"


def test_the_sound_note_decides_as_it_does_for_the_take(monkeypatch):
    monkeypatch.setattr(la, "_one_speaker", lambda *_: True)
    doc = _doc((("P1", "B1", "고개를 든다."),))
    shot = {**doc["direction"]["shots"][0], "audio_intent": "속삭이는 목소리만 들린다."}
    assert la.asked_loudness(doc, shot, "B1", "P1") == "whisper" and la.asked_loudness(doc, shot, "B1", "P1", alone=False) == "loud"


@pytest.mark.asyncio
async def test_the_cut_asks_the_approved_direction_and_goes_on_without_it(monkeypatch):
    doc = _doc((("P1", "B1", "다급하게 소리친다."), ("P2", "B2", "귓가에 속삭인다.")))

    class Runs:
        async def get_direction(self, *ids):
            return doc

    async def run_doc(runs, ids):
        return {"script": {"scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "actor_refs": ["P1"]},
                                                 {"beat_id": "B2", "kind": "dialogue", "actor_refs": ["P2"]}]}]}}

    monkeypatch.setattr(rc3_cut_generation, "_run_doc", run_doc)
    clip = {"dialogueTiming": [{"beatId": "B1", "startSec": 0, "endSec": 1}, {"beatId": "B2", "startSec": 1, "endSec": 2}]}

    async def ask(runs, plan_doc):
        return await rc3_cut_generation._asked_loudness(runs, ("p", "r", "e", "x"), plan_doc, [{"shot_id": "SH1"}], {"SH1": clip})

    assert await ask(Runs(), {}) == {("SH1", "B1"): "shout", ("SH1", "B2"): "whisper"}
    assert await ask(Runs(), {"lineDirection": {"B1": {"loudness": "soft"}}}) == {("SH1", "B1"): "soft", ("SH1", "B2"): "whisper"}
    assert await ask(None, {}) == {}
    real = la.asked_loudness

    def one_unreadable(doc, shot, beat, *rest):
        if beat == "B2":
            raise ValueError("unreadable")
        return real(doc, shot, beat, *rest)

    monkeypatch.setattr(la, "asked_loudness", one_unreadable)
    assert await ask(Runs(), {}) == {("SH1", "B1"): "shout"}


@pytest.mark.asyncio
async def test_the_cut_lays_a_line_as_loud_as_it_is_asked(env, monkeypatch):  # noqa: F811
    async def asked(*_):
        return {("SH1", ""): "whisper"}

    before, _ = await _cut(env, monkeypatch)
    monkeypatch.setattr(rc3_cut_generation, "_asked_loudness", asked)
    env.runs.cut_writes.clear()
    after, _ = await _cut(env, monkeypatch)
    gain = [next(x for x in cut["audioLevels"] if x["shotId"] == "SH1")["lines"][0]["gainDb"] for cut in (before, after)]
    assert gain == [7.0, 6.0]  # 3 LU under the film as it was played, 4 as a whisper


# --- the clip handler, and off ----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "lipsynced", "start"), [(True, False, 2.75), (False, False, 0.3), (True, True, 1.3)])
async def test_a_laid_line_waits_only_where_nobody_is_synced_and_only_with_the_switch(monkeypatch, tmp_path, on, lipsynced, start):
    monkeypatch.setattr(clips.settings, "rc4_line_acting_enabled", on)
    wire_layers(None, monkeypatch)
    doc = _doc((("P1", "B1", "문을 연다."), ("P1", "B2", "손을 뻗는다."), ("P1", "B3", "소리친다."), ("P1", "B4", "멈춰 선다.")),
               ("B1", "B2", "B3", "B4"))
    fields = {"dialogueTiming": [{"beatId": "B0", "startSec": 0.2, "endSec": 1.0}] if lipsynced else []}
    line = {"lineId": "B3", "shotId": "SH1", "speaker": "P1", "text": "가지마!"}
    await clips._lay_dialogue(b"V", [line], fields, str(tmp_path), clips.FfmpegMedia(), "p1", doc, {}, clip_sec=5.5, has_audio=True,
                              lipsynced=lipsynced, book_tts=None, book_stt=None)
    assert "error" not in fields.get("dialogueLayers", {}), fields
    placed = next(t for t in fields["dialogueTiming"] if t.get("beatId") == "B3")
    assert placed["startSec"] == pytest.approx(start, abs=0.02)


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_a_re_voiced_line_keeps_one_pace_only_with_the_switch(monkeypatch, tmp_path, on):
    laid = []

    class Media:
        async def run_ffmpeg(self, args, label):
            laid.append(args[args.index("-filter_complex") + 1].count("atempo="))
            with open(args[-1], "wb") as f:
                f.write(b"WAV")

    monkeypatch.setattr(clips.get_settings(), "rc4_line_acting_enabled", on)
    attempt = {}
    take = rc3_lipsync.LineAudio(audio=b"mp3", words=TAKE_31)
    assert await clips._line_on_mouth(take, LINE_31, HEARD_31, 4.0, str(tmp_path), Media(), attempt)
    assert laid == [1 if on else 5] and ("laid" in attempt) is on


def test_a_whole_phrase_is_tried_before_its_pairs():
    """3-1 made again at 6 s (2027-01-01): five paces from 1.21 to 1.0, though one pace of 1.11 fits every word."""
    take = _w(("아니,", 0.26, 0.52), ("왜", 0.8, 0.9), ("남의", 1.06, 1.24), ("집", 1.3, 1.38), ("문", 1.52, 1.58),
                  ("앞에", 1.72, 1.82), ("서", 1.88, 1.98), ("있-", 2.04, 2.08))
    mouth = _w(("아니,", 4.42, 4.62), ("왜", 4.8, 4.9), ("남의", 5.12, 5.24), ("집", 5.3, 5.38), ("문", 5.52, 5.58),
                   ("앞에", 5.72, 5.82), ("서", 5.88, 5.98), ("있-", 6.02, 6.06))
    pieces = [s for s in vs.even_segments(take, mouth, even=True) if not s.get("breath")]
    assert len(pieces) == 1 and 1.05 < pieces[0]["tempo"] < 1.2
    late = [w["start"] - m["start"] for w, m in zip(vs.warped_words(take, pieces), mouth, strict=True)]
    assert -vs.CHECKED[0] - 0.001 <= min(late) and max(late) <= vs.CHECKED[1] + 0.001
    assert len(vs.even_segments(take, mouth)) > 1  # the switch off: as before


def test_a_word_drawn_out_rings_into_the_silence_after_it_and_not_into_the_next_word():
    """3-3 (2027-01-01): "잠깐…" was played at 1.78 times its pace, with a second of silence behind it."""
    take = _w(("잠깐…", 0.2, 1.0), ("지금,", 1.6, 1.9))
    quiet, busy = _w(("잠깐…", 0.36, 0.62), ("지금,", 1.9, 2.2)), _w(("잠깐…", 0.36, 0.62), ("지금,", 0.72, 1.02))
    before, after = vs.even_segments(take, quiet), [s for s in vs.even_segments(take, quiet, even=True, clip_sec=6.0) if not s.get("breath")]
    assert before[0]["tempo"] > 1.6 and after[0]["tempo"] < before[0]["tempo"] - 0.25
    assert after[0]["seed_start"] == before[0]["seed_start"] and after[0]["seed_end"] <= before[0]["seed_end"] + vs.RING_S + 0.001
    words = vs.warped_words(take, after)
    assert words[0]["end"] - 0.62 <= vs.SAVED_LATE_S and abs(words[0]["start"] - 0.36) < abs(vs.warped_words(take, before)[0]["start"] - 0.36)
    close = [s for s in vs.even_segments(take, busy, even=True, clip_sec=6.0) if not s.get("breath")]
    assert close[0]["seed_end"] == vs.even_segments(take, busy)[0]["seed_end"]
    last = [s for s in vs.even_segments(take[:1], quiet[:1], even=True, clip_sec=0.75) if not s.get("breath")]
    assert last[0]["seed_end"] <= 0.75  # nor past the end of the clip


def test_the_last_word_of_a_rung_out_piece_does_not_begin_noticeably_later():
    words = _w(("a", 0.0, 0.4), ("b", 0.8, 1.6))
    piece = {"text": "a b", "ref_start": 0.0, "ref_end": 1.6, "seed_start": 1.0, "seed_end": 2.0, "tempo": 1.6}
    (rung,) = vs.rung_out([piece], words, None)
    assert 2.0 < rung["seed_end"] and vs.warped_words(words, [rung])[1]["start"] - 1.5 <= vs.RING_START_S + 0.002
    easy = {**piece, "seed_end": 2.5, "tempo": 1.07}
    assert vs.rung_out([easy], words, None) == [easy] and vs.rung_out([piece], [], None) == [piece]


def test_a_line_without_a_mouth_gives_up_its_pauses_then_a_little_pace_for_its_moment():
    words = _w(("야!", 0.6, 1.1), ("가지마!", 1.2, 2.2), ("무슨", 2.9, 3.3), ("뜻이야?!", 3.4, 4.4))
    assert vs.hurried(words, 4.5, 0.0) is None and vs.hurried([{"text": "야!", "start": None, "end": None}], 1.0, 0.5) is None
    pieces, laid = vs.hurried(words, 4.5, 0.3)
    assert len(pieces) == 2 and "tempo" not in pieces[0] and pieces[0]["start"] == 0.0  # the breath before it stays
    assert laid[2]["start"] - laid[1]["end"] == pytest.approx(0.4, abs=0.002) and laid[-1]["end"] == pytest.approx(4.1, abs=0.002)
    assert laid[0]["start"] == 0.6
    # A pause that is meant ("잠깐… 뭐라고?") is not lost for a hundredth of a second, and the longest gives way first.
    slow = _w(("잠깐…", 0.0, 0.5), ("뭐라고?", 2.0, 2.6), ("응?", 3.1, 3.4))
    assert vs.hurried(slow, 3.5, 0.01) is None
    _, laid = vs.hurried(slow, 3.5, 0.2)
    assert laid[1]["start"] - laid[0]["end"] == pytest.approx(1.3, abs=0.002) and laid[2]["start"] - laid[1]["end"] == pytest.approx(0.5)
    pieces, laid = vs.hurried(words, 4.5, 2.0)
    assert pieces[0]["tempo"] == vs.HURRIED and laid[-1]["end"] == pytest.approx(4.0 / 1.1, abs=0.01)
    assert "atempo=1.1000," in " ".join(vs.mix_args("a", pieces, "b"))
    assert "atempo" not in " ".join(vs.mix_args("a", [{"start": 0, "end": 1, "at": 0}], "b"))


@pytest.mark.asyncio
async def test_a_laid_line_is_made_shorter_only_when_its_moment_has_no_room(monkeypatch, tmp_path):
    made = []

    class Media:
        async def video_duration(self, path):
            return 5.0

        async def run_ffmpeg(self, args, label):
            made.append(" ".join(map(str, args)))
            with open(args[-1], "wb") as f:
                f.write(b"W")

    def voice():
        return {"audio": b"mp3", "words": _w(("야!", 0.6, 1.1), ("가지마!", 1.2, 2.2), ("뜻이야?!", 2.9, 4.4))}

    (kept,) = await clips._to_their_moments([voice()], [0.2], 6.0, str(tmp_path), Media())
    assert kept["audio"] == b"mp3" and not made
    (short,) = await clips._to_their_moments([voice()], [0.5], 6.0, str(tmp_path), Media())
    assert short["audio"] == b"W" and "end=5.0" in made[0] and short["words"][-1]["end"] < 3.7  # its voice dies away after the last word

    class Broken(Media):
        async def run_ffmpeg(self, *_):
            raise RuntimeError("ffmpeg")

    assert (await clips._to_their_moments([voice()], [0.5], 6.0, str(tmp_path), Broken()))[0]["audio"] == b"mp3"


def test_a_word_is_never_rung_out_past_what_a_viewer_accepts():
    words = _w(("a", 0.0, 0.4), ("b", 0.8, 1.6))
    piece = {"text": "a b", "ref_start": 0.0, "ref_end": 1.6, "seed_start": 1.0, "seed_end": 2.0, "tempo": 1.6}
    mouth = [{"start": 1.0}, {"start": 1.5 - 0.185}]  # "b" is laid 0.185 s after its mouth as it is
    (rung,) = vs.rung_out([piece], words, None, mouth, vs.FINISHED[1])
    assert vs.warped_words(words, [rung])[1]["start"] - mouth[1]["start"] <= max(0.185, vs.FINISHED[1]) + 0.002
    (free,) = vs.rung_out([piece], words, None, [{"start": 1.0}, {"start": None}], vs.FINISHED[1])
    assert free["seed_end"] >= rung["seed_end"]

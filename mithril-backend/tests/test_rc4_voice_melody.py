"""Owner review of 1-4, 2027-01-01: "a loud voice is not a shrill one; when Eunho vanishes her voice is flat. Shouldn't a voice
rise and fall with the feeling?" (``rc4_voice_melody_enabled``, ``app/core/rc4_voice_melody.py``). Offline, $0."""

from __future__ import annotations

import math
from array import array

import pytest

from app.config import Settings
from app.core import rc3_audio_qa, rc3_voice_performance
from app.core import rc4_line_acting as la
from app.core import rc4_voice_melody as vm
from app.workers.handlers import rc3_lipsync
from tests.test_rc4_line_acting import _doc

pytestmark = pytest.mark.rc4_audio

SHOUT = {"id": "B1", "text": "야! 가지마. 지금 그 말이 무슨 뜻이야?!"}


def _compiled(note, text=SHOUT["text"], *, melody=True, expressiveness=None, **doc):
    found = _doc((("P1", "B1", note),), **doc)
    facts = la.line_facts(found, [{"id": "B1", "text": text}], ["SH1"], "P1")
    return la.compile_lines(facts, voice_id="v", model="m", expressiveness=expressiveness, melody=melody)


# --- what is asked ----------------------------------------------------------------------------------------------------------


def test_a_shout_after_somebody_who_vanishes_is_asked_high_free_and_without_a_full_stop():
    before, after = _compiled("다급하게 소리친다.", melody=False), _compiled("다급하게 소리친다.")
    assert "가지마." in before.spoken and "high-pitched" not in before.spoken and "stability" not in (before.voice_settings or {})
    assert after.spoken.startswith("[screaming][desperate] 야! 가지마! [panicked][voice cracking] 지금") and "가지마! " in after.spoken and "가지마." not in after.spoken
    assert after.voice_settings["stability"] == 0.0 and after.sources["melody"] == {"high": True, "move": vm.WIDE}
    assert after.key != before.key and "melody" not in before.sources
    assert after.segments[0]["text"] == before.segments[0]["text"]  # what is recorded of the line is the script's


@pytest.mark.parametrize(("feelings", "nuance", "loudness", "text", "high", "move"), [
    (["urgent"], None, "shout", "", True, vm.WIDE), ([], "fear.panic", "shout", "", True, vm.WIDE),
    (["angry"], "anger.open", "shout", "", False, vm.WIDE),  # loud is not shrill
    (["excited"], None, None, "", True, vm.WIDE), ([], "smile.joyful", None, "", True, vm.WIDE),
    (["indignant"], "anger.open", "loud", "", False, vm.WIDE), ([], "cry.grief", None, "", False, vm.WIDE),
    (["firm"], "social.determination", "loud", "이거 놔요!", False, vm.WIDE), (["firm"], None, "loud", "앉으세요.", False, vm.LITTLE),
    (["calm"], None, "loud", "Stop!", False, vm.LITTLE), (["calm"], "neutral.calm", None, "", False, vm.LITTLE),
    (["fearful"], "fear.dread", "whisper", "", False, vm.LITTLE), ([], "anger.cold", None, "", False, vm.LITTLE),
    ([], "smile.affectionate", None, "", False, vm.SOME), ([], None, None, "", False, vm.SOME)])
def test_a_feeling_says_how_a_voice_moves(feelings, nuance, loudness, text, high, move):
    assert vm.asked(feelings, nuance, loudness, 4, text) == {"high": high, "move": move}


def test_a_weak_feeling_asks_for_less():
    assert vm.asked([], "surprise.shock", None, 1) == {"high": False, "move": vm.SOME}


@pytest.mark.parametrize(("text", "loudness", "said"), [
    ("가지마. 어디 가?", "shout", "가지마! 어디 가?!"), ("Don't go. Mr. Kim, J. Park, stop...", "shout", "Don't go! Mr. Kim, J. Park, stop..."),
    ("뭐라고…? 안 돼!", "shout", "뭐라고…?! 안 돼!"), ("무슨 뜻이야?!", "shout", "무슨 뜻이야?!"), ("3.5초야.", "shout", "3.5초야!"),
    ("가지마.", None, "가지마."), ("가지마.", "whisper", "가지마.")])
def test_only_the_marks_of_a_shout_change(text, loudness, said):
    assert vm.said(text, loudness, {"high": True, "move": vm.WIDE}) == said


def test_a_steadier_voice_the_person_chose_is_kept_and_a_calm_line_is_as_before():
    assert (_compiled("다급하게 소리친다.", expressiveness="robust").voice_settings or {}).get("stability") != 0.0
    calm, same = (_compiled("차분하게 말한다.", "잊지마.", melody=m, nuance="neutral.calm", loudness="normal") for m in (True, False))
    assert (calm.spoken, calm.voice_settings, calm.key) == (same.spoken, same.voice_settings, same.key)


# --- what a take does -------------------------------------------------------------------------------------------------------


def _tone(hertz, seconds=1.5):
    """A voice-like sound whose pitch goes through ``hertz``."""
    out, phase, n = array("h"), 0.0, int(seconds * vm.RATE)
    for i in range(n):
        x = i / n * (len(hertz) - 1)
        at = int(x)
        phase += 2 * math.pi * (hertz[at] + (hertz[min(at + 1, len(hertz) - 1)] - hertz[at]) * (x - at)) / vm.RATE
        out.append(int(9000 * (math.sin(phase) * 0.5 + math.sin(2 * phase) * 0.35 + math.sin(3 * phase) * 0.15)))
    return out.tobytes()


@pytest.mark.parametrize("hz", [95, 220, 420, 650])
def test_the_pitch_of_a_voice_is_read_not_its_double_or_half(hz):
    found = vm.measured(vm.contour(_tone([hz])))
    assert found["hz"] == pytest.approx(hz, rel=0.01) and found["move"] < 0.3


def test_a_voice_that_rises_and_falls_is_told_from_a_flat_one():
    moving, level = (vm.measured(vm.contour(_tone(h))) for h in ([300, 520, 300], [320, 340, 320]))
    assert 8 < moving["move"] < 10 and level["move"] < 1.5 and 480 < moving["top"] < 530
    target = {"high": True, "move": 6.0}
    assert vm.flat(level, target) and not vm.flat(moving, target) and not vm.flat(None, target)
    assert vm.contour(b"") == [] and vm.contour(bytes(16000)) == [] and vm.measured([]) is None


def test_the_best_take_says_the_line_moves_and_goes_high():
    flat_, good, high = {"hz": 320, "top": 340, "move": 2.0}, {"hz": 330, "top": 480, "move": 9.0}, {"hz": 400, "top": 620, "move": 9.0}
    up, free = {"high": True, "move": 9.0}, {"high": False, "move": 9.0}
    assert vm.best([flat_, good, high], up, [True] * 3) == 2
    assert vm.best([flat_, good, high], free, [True] * 3) == 1  # not shriller for its own sake
    assert vm.best([flat_, good, high], up, [True, True, False]) == 1  # a take that does not say the line is not used
    assert vm.best([None, flat_], up, [True, True]) == 1 and vm.best([None, None], up, [False, True]) == 1


def test_a_flat_voice_is_reported():
    told = rc3_audio_qa.melody_check({"takes": [{"move": 4.2}], "take": 0, "move": 9.0, "flat": True})
    assert told["level"] == "warn" and "4 semitones" in told["message"]
    assert rc3_audio_qa.melody_check({"takes": [None], "take": 0, "move": 9.0, "flat": False})["level"] == "ok"


# --- buying the takes -------------------------------------------------------------------------------------------------------


@pytest.fixture
def studio(monkeypatch):
    """A voice service that makes one sound per seed, and the stores beside it."""
    class Studio:
        made: list[tuple[str, int]] = []
        sounds: dict[int, list[float]] = {}
        broken: set[int] = set()
        booked: list[int] = []
        words: dict[int, str] = {}
        audio: dict[str, bytes] = {}

    studio = Studio()
    studio.made, studio.sounds, studio.broken, studio.booked, studio.words, studio.audio = [], {}, set(), [], {}, {}
    audio, words = studio.audio, {}

    async def synth(text, voice, key, *, seed=None, **_):
        n = (seed - studio.seed) // vm.SEED_STEP
        if n in studio.broken:
            raise RuntimeError("quota")
        studio.made.append((text, n))
        return str(n).encode()

    async def heard(data, key, **_):
        said = studio.words.get(int(data), SHOUT["text"]).split()
        return [{"text": t, "start": i / 2, "end": i / 2 + 0.3} for i, t in enumerate(said)]

    async def pcm(data):
        return _tone(studio.sounds.get(int(data), [300, 310]))

    async def get(store, project, key):
        return store.get(key)

    async def put(store, project, key, value):
        store[key] = value

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", heard)
    monkeypatch.setattr(rc3_lipsync, "_pcm", pcm)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_cache", lambda p, k: get(audio, p, k))
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_cache", lambda p, k, v: put(audio, p, k, v))
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_transcript", lambda p, k: get(words, p, k))
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_transcript", lambda p, k, v: put(words, p, k, v))
    return studio


async def _line(studio, delivery):
    studio.seed = delivery.seed

    async def book(characters):
        studio.booked.append(characters)

    return await rc3_lipsync.v3_line("p", SHOUT["text"], "v", delivery.key, "k", book, delivery=delivery)


@pytest.mark.asyncio
async def test_a_raised_voice_is_made_three_times_and_the_best_is_used_and_kept(studio):
    studio.sounds = {0: [320, 340], 1: [300, 620, 300], 2: [300, 420, 300]}
    delivery = _compiled("다급하게 소리친다.")
    assert (await _line(studio, delivery)).audio == b"1"
    assert [n for _, n in studio.made] == [0, 1, 2] and len(studio.booked) == 3  # every take is paid for and booked
    found = delivery.record()["sources"]["melody"]
    assert found["take"] == 1 and len(found["takes"]) == 3 and found["flat"] is False
    again = _compiled("다급하게 소리친다.")
    assert (await _line(studio, again)).audio == b"1" and len(studio.made) == 3  # nothing is bought again
    assert again.sources["melody"]["take"] == 1


@pytest.mark.asyncio
async def test_another_line_is_made_again_only_while_it_is_flat(studio):
    studio.sounds = {0: [200, 205], 1: [180, 300, 180]}
    assert (await _line(studio, _compiled("다정하게 속삭인다."))).audio == b"1"
    assert [n for _, n in studio.made] == [0, 1]


@pytest.mark.asyncio
async def test_a_take_that_fails_or_is_not_measured_never_fails_the_line(studio, monkeypatch):
    studio.broken = {1}
    delivery = _compiled("다급하게 소리친다.")
    assert (await _line(studio, delivery)).audio == b"0" and delivery.sources["melody"]["flat"] is True
    studio.broken = set()
    assert (await _line(studio, _compiled("다급하게 소리친다."))).audio == b"0" and len(studio.made) == 3  # it tries again

    async def no_ffmpeg(_):
        raise FileNotFoundError("ffmpeg")

    studio.made.clear()
    measures = rc3_lipsync._pcm
    monkeypatch.setattr(rc3_lipsync, "_pcm", no_ffmpeg)
    assert (await _line(studio, _compiled("겁에 질려 소리친다."))).audio == b"0" and len(studio.made) == 3
    monkeypatch.setattr(rc3_lipsync, "_pcm", measures)
    studio.sounds = {2: [300, 620, 300]}
    assert (await _line(studio, _compiled("겁에 질려 소리친다."))).audio == b"2" and len(studio.made) == 3  # measured after all, nothing bought
    studio.broken = {0}
    with pytest.raises(RuntimeError):
        await _line(studio, _compiled("기쁘게 소리친다."))


@pytest.mark.asyncio
async def test_off_one_take_is_made_with_todays_request(studio):
    assert Settings.model_fields["rc4_voice_melody_enabled"].default is False
    delivery = _compiled("다급하게 소리친다.", melody=False)
    assert isinstance(delivery, rc3_voice_performance.Delivery)
    await _line(studio, delivery)
    assert studio.made == [(delivery.spoken, 0)]


@pytest.mark.parametrize("on", [True, False])
def test_the_switch_decides_whether_a_line_is_asked_to_move(monkeypatch, on):
    settings = rc3_lipsync.get_settings()
    for name in ("rc3_voice_performance_enabled", "rc3_performance_enabled", "rc3_scene_graph_enabled", "rc4_line_acting_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "rc4_voice_melody_enabled", on)
    made = rc3_lipsync.line_delivery(_doc((("P1", "B1", "다급하게 소리친다."),)), {"shot_ids": ["SH1"]}, "P1", SHOUT["text"], "v", None,
                                     beats=[SHOUT])
    assert ("melody" in made.sources) is on


@pytest.mark.asyncio
async def test_a_clips_check_says_when_one_of_its_voices_is_flat(monkeypatch, tmp_path):
    from app.workers.handlers import rc3_clip_generation as clips

    async def measure(path):
        return {}

    monkeypatch.setattr(clips.rc3_audio_qa, "run_measure", measure)

    def voiced(move):
        return {"sources": {"melody": {"high": True, "move": 9.0, "takes": [{"hz": 300, "top": 340, "move": move}], "take": 0, "flat": move < 9}}}

    fields = {"lipsyncDelivery": voiced(10.0), "lipsyncVoices": [{"speaker": "P1"}, {"directed": voiced(8.0)}], "dialogueLayers": {"placed": [{"directed": voiced(3.0)}, {"lineId": "B2"}]}}
    found = (await clips._audio_qa(b"V", str(tmp_path), fields, None))["checks"]
    assert [c["level"] for c in found if c["kind"] == "melody"] == ["ok", "warn", "warn"]
    none = (await clips._audio_qa(b"V", str(tmp_path), {"lipsyncDelivery": {"sources": {}}}, None))["checks"]
    assert not [c for c in none if c["kind"] == "melody"]


def test_only_a_cry_of_panic_is_screamed():
    assert "[excited]" in _compiled("신나서 크게 소리친다.").spoken and "screaming" not in _compiled("신나서 크게 소리친다.").spoken
    assert vm.panic([], "fear.panic", "shout") and vm.panic(["urgent"], None, "shout")
    assert not vm.panic(["urgent"], None, "whisper") and not vm.panic(["angry"], "anger.open", "shout") and not vm.panic([], "fear.dread", "shout")
    for named in (["angry"], ["excited"], ["urgent", "angry"]):  # the note says how it is shouted, not the face
        assert not vm.panic(named, "fear.panic", "shout")
    assert "[angry]" in _compiled("화난 목소리로 소리친다.").spoken and "screaming" not in _compiled("화난 목소리로 소리친다.").spoken


def test_a_short_title_or_a_number_is_no_end_of_a_cry():
    wide = {"high": True, "move": 9.0}
    assert vm.said("Capt. Lee, run.", "shout", wide) == "Capt. Lee, run!" and vm.said("Lt. Kim vs. Prof. Oh.", "shout", wide) == "Lt. Kim vs. Prof. Oh!"
    assert vm.said("No. 5, go. No.", "shout", wide) == "No. 5, go! No!"


@pytest.mark.parametrize("text,heard,ok", [("Don't go.", "don't go", True), ("잘 가.", "잘 까.", True), ("세 시야.", "3시야.", True),
                                           ("잘 가.", "안녕하세요", False), ("잘 가.", "", False), ("…", "", False)])
def test_how_a_word_is_spelled_buys_no_other_take(text, heard, ok):
    assert vm.says(text, [{"text": t} for t in heard.split()]) is ok


@pytest.mark.asyncio
async def test_a_voice_that_says_words_twice_is_still_made_three_times_at_most(studio, monkeypatch):
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc4_clip_review_words_enabled", True)
    twice = SHOUT["text"] + " " + SHOUT["text"]
    studio.words = {0: twice, 1: twice, 2: twice}
    await _line(studio, _compiled("다급하게 소리친다."))
    assert len(studio.made) == 3
    studio.made.clear()
    studio.words, studio.sounds = {0: twice}, {1: [180, 300, 180]}
    assert (await _line(studio, _compiled("다정하게 속삭인다."))).audio == b"1" and len(studio.made) == 2


@pytest.mark.asyncio
async def test_when_the_chosen_sound_is_gone_the_next_best_is_the_line(studio):
    studio.sounds = {0: [300, 420, 300], 1: [300, 620, 300], 2: [320, 340]}
    assert (await _line(studio, _compiled("다급하게 소리친다."))).audio == b"1"
    for key in [k for k, v in studio.audio.items() if v == b"1"]:
        del studio.audio[key]
    studio.broken = {1}
    again = _compiled("다급하게 소리친다.")
    assert (await _line(studio, again)).audio == b"0" and again.sources["melody"]["take"] == 0

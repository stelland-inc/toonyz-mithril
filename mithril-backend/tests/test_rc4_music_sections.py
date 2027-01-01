"""The music by sections of the story, and its silences (owner 2026-12-31, ``rc4_music_sections_enabled``). Offline, $0:
nothing is composed."""

import dataclasses
import json
import re

import pytest

from app.core import rc4_clip_joins, video_cut
from app.core import rc4_music_sections as m
from app.core import rc4_story_music as base
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_sound
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_music_handler import env  # noqa: F401
from tests.test_rc3_sound import sound  # noqa: F401
from tests.test_rc4_story_music import PLAN, _cut, _told, scored  # noqa: F401


@pytest.fixture(autouse=True)
def nothing_goes_on(monkeypatch):
    monkeypatch.setattr(rc4_clip_joins, "going_on", lambda *a: {})


def _doc(shots, tensions, land=(), turns=None):
    """``shots``: (id, scene, note)."""
    return {"direction": {"shots": [{"shot_id": s, "scene_id": scene, "audio_intent": note, "primary_beat_ids": [f"beat_{s}"]}
                                    for s, scene, note in shots]},
            "reading": {"scenes": [{"scene_id": s, "tension": t, "turn": (turns or {}).get(s, "")} for s, t in tensions.items()],
                        "must_land": [{"beat_id": f"beat_{s}"} for s in land]}}


def _score(doc, seconds, lines=None, **kw):
    return m.score(doc, {}, None, [s["shot_id"] for s in doc["direction"]["shots"]], seconds, lines, **kw)


def _music(note):
    return [(c["music"]["styles"], c["music"]["dynamics"]) for c in m.clauses(note) if c["music"]]


def _gaps(note, length=10.0, lines=None):
    return [(round(g["start"], 1), round(g["end"], 1), g["all"], g["out"]) for g in m.read_shot(note, length, lines)["silent"]]


# --- what of a note is music --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("note", "said"), [
    ("아이들의 맑은 웃음소리와 바람 소리가 섞인다.", []),
    ("가슴팍에 쿵 부딪히는 소리, 귓가에 속삭임.", []),
    ("Children laugh and a door slams; she whispers.", []),
    ("은호의 차가운 중저음 목소리가 복도에 울린다.", []),  # a deep voice is no drone
    ("백은호의 묵직한 저음이 울려 퍼진다.", []),
    ("a silence broken only by the jingle of the brass key", []),
    ("거실 라디오에서 옛 노래와 음악이 흘러나온다.", []),  # music of the story, not its score
    ("The radio plays a slow song.", []),
    ("따뜻한 피아노 선율이 흐른다.", [(["warm", "solo piano"], None)]),
    ("Low strings swell under the scene.", [(["low sustained strings"], "builds")]),
    ("무거운 저음의 잔향이 희미하게 깔린다.", [(["very low sustained drone", "a long echoing tail"], "faint")]),
    ("새소리가 들리다가, 낮은 현음이 얇게 깔린다.", [(["low sustained strings"], "faint")]),
    ("The door slams, then a thin high string note creeps in.", [(["a thin high string note"], "faint")]),
])
def test_only_what_is_said_of_the_music_is_music(note, said):
    assert _music(note) == said


# --- where it is silent -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("note", "where"), [
    ("새소리가 들린다.", []),
    ("현악 선율이 끊김 없이 이어진다.", []),
    ("나린의 외침이 뚝 끊긴다.", []),  # a voice stops, not the music
    ("백은호의 침묵이 무겁게 내려앉는다.", []),
    ("The chair scrapes and stops.", []),
    ("음악은 없다.", [(0, 10, False, m.SOFT_OUT)]),
    ("Rain against the windows. No music.", [(0, 10, False, m.SOFT_OUT)]),
    ("배경 음악이 전혀 없는 팽팽한 정적 속에 단호한 목소리.", [(0, 10, False, m.SOFT_OUT)]),
    ("배경음이 뚝 끊긴다.", [(0, 10, True, m.HARD)]),  # all the shot says: it is cut off as the shot begins
    ("Footsteps fade down the hall. The music cuts out.", [(6.1, 10, False, m.HARD)]),
    ("완전한 정적이 흐른다.", [(0, 10, False, m.SOFT_OUT)]),
])
def test_where_a_note_stops_the_music(note, where):
    assert _gaps(note) == where


def test_a_silence_lies_between_the_lines_the_note_puts_it_between():
    lines = [(1.0, 3.0), (7.0, 9.0)]
    note = "나린의 외침이 울린다. 잠시 정적이 흐른 뒤, 나린의 중얼거림과 함께 낮은 현음이 깔린다."
    read = m.read_shot(note, 12.0, lines)
    (gap,), (music,) = read["silent"], read["music"]
    assert 3.0 <= gap["start"] < 5.5 and gap["end"] == music["start"] == 7.0 and not gap["open"]
    english = m.read_shot("Her voice rings out. Then heavy silence falls. Her whisper returns, with low strings underneath.", 12.0, lines)
    assert english["silent"][0]["start"] == pytest.approx(3.0, abs=0.6) and english["music"][0]["styles"] == ["low sustained strings"]
    # The last word is where the note says it is, however many lines there are.
    assert m.read_shot("소년의 목소리만 남는다. 마지막 말이 끝날 무렵 높은 현음이 깔린다.", 12.0, lines)["music"][0]["start"] >= 9.0


def test_music_in_a_silence_is_faint_music():
    read = m.read_shot("완전한 정적 속에 저음의 잔향이 희미하게 깔린다.", 8.0)
    assert read["silent"] == [] and read["music"][0]["dynamics"] == m.FAINT


# --- the whole cut ------------------------------------------------------------------------------------------------------


SHOTS = [("A1", "A", "잔잔한 현악 선율이 흐른다."), ("A2", "A", "새소리가 들린다."), ("A3", "A", "발소리."),
         ("B1", "B", "복도의 생활 소음이 완전히 비워지고 정적이 흐른다."), ("B2", "B", "문이 열린다."),
         ("B3", "B", "배경음이 사라진 공간에서 속삭임이 들린다."), ("B4", "B", "낮은 현음이 서서히 고조된다.")]
DOC = _doc(SHOTS, {"A": 2, "B": 5}, land=("B4",))
SECONDS = [6.0, 5.0, 4.0, 5.0, 5.0, 4.0, 9.0]


def test_clips_that_ask_for_the_same_are_one_section_and_a_snippet_between_silences_stays_silent():
    told = _score(DOC, SECONDS)
    (piece,) = told["pieces"]
    assert [(p["start"], p["length"], p["rest"]) for p in piece["parts"]] == [(0, 15, False), (15, 14, True), (29, 9, False)]
    assert [(g["start"], g["end"]) for g in told["silent"]] == [(15, 29)]
    # The place itself is heard again between the two (B2).
    assert [(g["start"], g["end"]) for g in m.quiet_place(told["silent"])] == [(15, 20), (25, 29)]
    # A long stretch between them is music again.
    assert len(_score(DOC, [6.0, 5.0, 4.0, 5.0, 12.0, 4.0, 9.0])["silent"]) == 2


def test_the_peak_is_where_a_moment_must_land():
    shots = DOC["direction"]["shots"]
    level = m.levels(shots, {"A": 2, "B": 5}, {"beat_B3"})
    assert [level[s] for s in ("A1", "B1", "B2", "B3", "B4")] == [2, 2, 4, 5, 4]
    assert set(m.levels(shots, {"A": 2, "B": 5}, set()).values()) == {2, 5}  # nothing must land: the scene's own


def test_music_no_note_asks_for_takes_the_scenes_feeling_but_never_calm_at_a_height():
    doc = _doc([("A1", "A", "발소리."), ("A2", "A", "문소리.")], {"A": 3}, turns={"A": "따뜻한 인사가 불안으로 바뀐다"})
    assert _score(doc, [8.0, 8.0])["pieces"][0]["parts"][0]["moods"] != []
    calm = _doc([("A1", "A", "발소리.")], {"A": 5}, turns={"A": "따뜻한 하루"})
    assert _score(calm, [9.0])["pieces"][0]["parts"][0]["moods"] == []


def test_no_section_is_too_short_when_it_can_join():
    notes = ["피아노 선율.", "긴장감 있는 낮은 현음.", "피아노 선율.", "긴장감 있는 낮은 현음."]
    doc = _doc([(f"A{i}", "A", n) for i, n in enumerate(notes)], {"A": 3})
    parts = _score(doc, [4.0, 3.0, 4.0, 3.0])["pieces"][0]["parts"]
    assert all(p["length"] >= m.MIN_SECTION_SEC for p in parts) and sum(p["length"] for p in parts) == 14


def test_a_direction_without_tensions_says_nothing_and_a_silent_story_buys_nothing():
    doc = _doc(SHOTS, {"A": 2, "B": 5})
    assert _score({**doc, "reading": {}}, SECONDS) is None
    quiet = _score(_doc([("A1", "A", "No music."), ("A2", "A", "음악은 없다.")], {"A": 2}), [5.0, 5.0])
    assert quiet["pieces"] == [] and [(g["start"], g["end"]) for g in quiet["silent"]] == [(0, 10)]


def test_a_clip_split_in_two_is_one_shot_and_a_clip_outside_the_plan_plays_on():
    once = _score(DOC, SECONDS)
    ids = [s[0] for s in SHOTS]
    split = m.score(DOC, {}, None, [ids[0], *ids], [2.0, 4.0, *SECONDS[1:]])
    assert split["pieces"] == once["pieces"] and split["silent"] == once["silent"]
    foreign = m.score(DOC, {}, None, ["A1", "X", "A2"], [6.0, 3.0, 6.0])
    assert [(p["start"], p["length"]) for p in foreign["pieces"][0]["parts"]] == [(0, 15)]


# --- what the music model is asked --------------------------------------------------------------------------------------


def test_every_section_shares_key_tempo_and_lead_and_the_provider_can_make_it():
    told = _score(DOC, SECONDS, project_id="p1")
    plan = m.composition(told["pieces"][0], told["identity"])
    assert len(told["identity"]) == 3 and re.match(r"in [A-G] (minor|major)$", told["identity"][0])
    assert _score(DOC, SECONDS, project_id="p1")["identity"] == told["identity"]
    chunks = plan["chunks"]
    assert all(set(told["identity"]) <= set(c["positive_styles"]) for c in chunks)
    assert all(3000 <= c["duration_ms"] <= 120000 and c["duration_ms"] % 500 == 0 for c in chunks)
    assert [c["text"] for c in chunks] == ["[Light]", "[Rest]", "[Peak]", "[Peak]"]
    assert "comes in out of silence" in chunks[2]["positive_styles"]
    assert not re.search("[가-힣]", json.dumps(plan, ensure_ascii=False))  # nothing of the story is sent


def test_a_faint_peak_is_not_asked_to_grip_and_a_spoken_section_leaves_room():
    doc = _doc([("A1", "A", "저음이 희미하게 깔린다.")], {"A": 5})
    (chunk, _) = m.composition(_score(doc, [10.0], [[(2.0, 4.0)]])["pieces"][0], [])["chunks"]
    assert chunk["text"] == "[Faint]" and m.UNDER in chunk["positive_styles"] and m.ROOM in chunk["positive_styles"]
    assert m.FEEL[5] not in chunk["positive_styles"]


def test_a_cut_longer_than_the_provider_makes_is_more_than_one_piece():
    doc = _doc([(f"A{i}", "A", "피아노 선율." if i % 2 else "긴장감 있는 낮은 현음.") for i in range(16)], {"A": 3})
    told = _score(doc, [60.0] * 16)
    assert len(told["pieces"]) == 2 and sum(p["length"] for p in told["pieces"]) == 960
    for piece in told["pieces"]:
        chunks = m.composition(piece, told["identity"])["chunks"]
        assert len(chunks) <= base.MAX_PARTS and sum(c["duration_ms"] for c in chunks) <= 600_000


def test_one_section_longer_than_the_provider_makes_is_split_too():
    told = _score(_doc([("A1", "A", "피아노 선율.")], {"A": 3}), [700.0])
    assert [round(p["length"]) for p in told["pieces"]] == [583, 117]
    for piece in told["pieces"]:
        assert base.length_sec(m.composition(piece, [])) <= 600


# --- several pieces (rc4_music_songs_enabled) ---------------------------------------------------------------------------

STORY = _doc([("A1", "A", "몽환적인 피아노 선율이 흐른다."), ("B1", "B", "Brisk, playful music."), ("C1", "C", "정적이 흐른다."),
              ("C2", "C", "긴장감 있는 낮은 현음이 고조된다."), ("C3", "C", "정적이 흐른다."), ("C4", "C", "저음이 희미하게 깔린다.")],
             {"A": 2, "B": 2, "C": 5})


def _songs(doc, seconds, **kw):
    return _score(doc, seconds, project_id="p1", songs=True, **kw)


def test_each_kind_of_scene_has_its_own_music_and_the_silence_between_two_is_not_bought():
    told = _songs(STORY, [10.0] * 6)
    assert [(p["kind"], p["start"], p["length"]) for p in told["pieces"]] == [
        ("tender", 0, 10), ("bright", 10, 10), ("tense", 30, 10), ("still", 50, 10)]
    assert all(not x["rest"] for p in told["pieces"] for x in p["parts"])
    own = [p["identity"] for p in told["pieces"]]
    assert len({i[1] for i in own}) == 4 and len({i[0].split()[1] for i in own}) == 1  # four tempos, one key note
    assert own[0][2] == "led by a solo piano" and own[1][2] == "led by pizzicato strings and light woodwinds"
    one = _score(STORY, [10.0] * 6, project_id="p1")
    assert len(one["pieces"]) == 1 and one["silent"] == told["silent"]
    kept = [m.composition(p, p["identity"]) for p in told["pieces"]]
    assert all(set(p["identity"]) <= set(c["positive_styles"]) for p, k in zip(told["pieces"], kept, strict=True) for c in k["chunks"])


@pytest.mark.parametrize(("note", "close"), [
    ("긴장감 있는 낮은 현음이 고조된다.", True), ("Tense low strings rise slowly.", True), ("긴장감 있는 피아노 선율이 흐른다.", True),
    ("긴장감 있는 묵직한 북소리가 울린다.", False), ("Tense music with pounding drums.", False), ("긴장감 있는 현악이 폭발하듯 터진다.", False)])
def test_a_quarrel_is_not_a_battle_unless_a_note_asks_for_something_big(note, close):
    (piece,) = _songs(_doc([("A1", "A", note)], {"A": 4}), [10.0])["pieces"]
    plan = m.composition(piece, piece["identity"])
    assert piece["kind"] == "tense" and bool(piece.get("close")) == close
    for chunk in plan["chunks"]:
        assert ("drums" in chunk["negative_styles"]) == close == ("battle music" in chunk["negative_styles"])
        assert any("BPM" in x for x in chunk["positive_styles"]) != close and (chunk["text"] == "[Quiet suspense]") == close
    if "피아노" in note:
        assert "led by a solo piano" in piece["identity"]


def test_only_a_tense_song_is_asked_for_without_drums():
    for piece in _songs(STORY, [10.0] * 6)["pieces"]:
        plan = m.composition(piece, piece["identity"])
        assert ("drums" in plan["chunks"][0]["negative_styles"]) == (piece["kind"] == "tense")


def test_music_of_the_same_kind_goes_on_over_a_new_scene_and_over_a_silence():
    doc = _doc([("A1", "A", "잔잔한 피아노 선율."), ("B1", "B", "정적이 흐른다."), ("B2", "B", "따뜻한 피아노 선율.")], {"A": 2, "B": 2})
    (piece,) = _songs(doc, [10.0, 6.0, 10.0])["pieces"]
    assert [x["rest"] for x in piece["parts"]] == [False, True, False] and piece["length"] == 26


def test_the_music_does_not_change_its_kind_in_the_middle_of_a_scene():
    doc = _doc([("A1", "A", "잔잔한 피아노 선율."), ("A2", "A", "긴장감 있는 낮은 현음.")], {"A": 5}, land=("A2",))
    assert len(_songs(doc, [10.0, 10.0])["pieces"]) == 1


def test_a_song_rings_on_under_the_next_but_not_into_a_silence():
    told = _songs(STORY, [10.0] * 6)
    ends = [(x[-1]["start"] + x[-1]["length"], x[-1]["fade_out"]) for x in (m.spans(p, told["silent"]) for p in told["pieces"])]
    assert ends[0] == (10 + m.OVER_SEC, m.OVER_SEC) and [e for e, _ in ends[1:]] == [20, 40, 60]


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_cut_has_several_pieces_only_with_the_switch(monkeypatch, on):
    cut_env, seen = _cut(monkeypatch, True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_music_sections_enabled", True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_music_songs_enabled", on)
    await _told(cut_env)
    ids, real = [x["shot_id"] for x in STORY["direction"]["shots"]], m.score
    monkeypatch.setattr(m, "score", lambda *args, **kw: real(STORY, {}, None, ids, [10.0] * 6, **kw))
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert len(seen[0]["pieces"]) == (4 if on else 1) and all(("identity" in p) == on for p in seen[0]["pieces"])


@pytest.mark.asyncio
async def test_each_piece_is_asked_for_with_its_own_identity(scored):  # noqa: F811
    told, ids = _songs(STORY, [10.0] * 6), [x["shot_id"] for x in STORY["direction"]["shots"]]
    layers, _ = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan={"scenes": [{**PLAN["scenes"][0], "shot_ids": ids}]}, shot_ids=ids, durations=[10.0] * 6,
        tmpdir=scored.tmp, pieces=told["pieces"], silent=told["silent"], shared=told["identity"])
    assert scored.scores == [m.composition(p, p["identity"]) for p in told["pieces"]]
    assert [(x.start, x.length) for x in layers if x.music] == [(0, 11.5), (10, 10), (30, 10), (50, 10)]


# --- the mix ------------------------------------------------------------------------------------------------------------


def test_the_track_goes_as_fast_as_the_note_says_and_comes_back_slowly():
    old = video_cut.music_envelope([10.0], [[]], [], 10.0, [(2.0, 4.0)])
    assert video_cut._trapezoid(2.0, 4.0, video_cut.MUTE_RAMP_SEC) in old
    new = video_cut.music_envelope([10.0], [[]], [], 10.0, [(2.0, 4.0, 0.12, 1.0)])
    gain = lambda t: _at(new, t) / _at(video_cut.music_envelope([10.0], [[]], [], 10.0), t)  # noqa: E731
    assert [round(gain(t), 2) for t in (1.85, 1.94, 2.0, 4.0, 4.5, 5.0)] == [1.0, 0.5, 0.0, 0.0, 0.5, 1.0]


def _at(expression, t):
    return eval(expression, {"clip": lambda x, a, b: min(max(x, a), b), "min": min, "max": max, "t": t})  # noqa: S307


def test_a_layer_may_end_faster_than_it_begins():
    layer = video_cut.SoundLayer("a", 1.0, 6.0, 0.2, music=True, fade=1.0)
    old = " ".join(video_cut.sound_mix_args("v", [layer], "o"))
    assert "afade=t=in:st=0:d=1.0" in old and "afade=t=out:st=5.0" in old
    new = " ".join(video_cut.sound_mix_args("v", [dataclasses.replace(layer, fade_out=0.12)], "o"))
    assert "afade=t=in:st=0:d=1.0" in new and "afade=t=out:st=5.88" in new and ":d=0.12" in new


def test_a_clips_lines_are_read_where_the_cut_has_them():
    timing = [{"startSec": 1.0, "endSec": 3.0}, {"startSec": 5.0, "endSec": 6.0}, {"beatId": "x"}]
    assert m.line_times(timing) == [(1.0, 3.0), (5.0, 6.0)] and m.line_times(None) == []
    assert m.line_times(timing, 2.0, 2.0) == [(0.0, 0.5), (1.5, 2.0)]


@pytest.mark.asyncio
async def test_the_sound_bed_lays_the_sections_and_the_place_falls_silent_only_where_it_does(scored):  # noqa: F811
    told, ids = _score(DOC, SECONDS), [s[0] for s in SHOTS]
    plan = {"scenes": [{**PLAN["scenes"][0], "shot_ids": ids}]}
    layers, report = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=ids, durations=SECONDS, tmpdir=scored.tmp,
        pieces=told["pieces"], silent=told["silent"], shared=told["identity"])
    assert scored.scores == [m.composition(told["pieces"][0], told["identity"])] and scored.music == []
    assert [(x.start, x.length, x.source_start) for x in layers if x.music] == [(0, 15, 0), (29, 9, 29)]
    assert [(x.start, x.length) for x in layers if x.loop] == [(0, 15), (20, 5), (29, 9)]
    assert next(x for x in layers if x.music).fade_out == m.SOFT_OUT


# --- when it stops: the finished clip and the approved reading ----------------------------------------------------------

DOOR = ["현관문이 닫혀 오는 소리 직후, 문짝이 구두에 걸리며 철컥하고 부딪히는 소리가 크게 울리고 배경음이 뚝 끊긴다.",
        "After the door swings to, it hits his shoe with a heavy thud and all sound cuts off abruptly."]


def _stop(note, length=4.0, lines=None, **heard):
    (gap,) = m.read_shot(note, length, lines, **heard)["silent"]
    return round(gap["start"], 2)


@pytest.mark.parametrize("note", DOOR)
def test_the_music_stops_when_the_door_hits_not_where_the_words_stand(note):
    assert m.hangs_on_a_sound(note)
    guess = _stop(note)
    assert _stop(note, events=[1.5]) == 1.5 != guess  # the clip check's second
    assert _stop(note, events=[1.5], sounds=[(0.2, 40.0), (1.82, 25.0), (2.1, 14.0)]) == 1.82  # and the clip's own sound
    assert _stop(note, sounds=[(0.2, 40.0)]) == guess  # nothing sounds near it


def test_a_voice_that_begins_is_not_the_door():
    assert _stop(DOOR[0], events=[1.5], sounds=[(1.4, 40.0), (2.1, 15.0)], lines=[(1.4, 1.85)]) == 2.1


@pytest.mark.parametrize("note", ["나린의 말이 끝나자 음악이 멈춘다.", "The music stops after her line.", "음악이 완전히 사라진다.",
                                  "거친 숨소리만 들리는 완전한 정적.", "빗소리가 이어진 뒤 음악이 멈춘다.", "The crackle of a fire. No music."])
def test_a_stop_that_waits_for_no_sound_keeps_its_place(note):
    assert not m.hangs_on_a_sound(note)
    assert _stop(note, lines=[(0.5, 1.5)]) == _stop(note, lines=[(0.5, 1.5)], events=[3.0], sounds=[(3.0, 50.0)])


def _held(withhold, note="발소리.", kind="dialogue", lines=((1.0, 3.0),), before=((5.0, 7.0),), **kw):
    doc = _doc([("A", "S", "따뜻한 피아노 선율이 흐른다."), ("B", "S", note), ("C", "S", "피아노 선율.")], {"S": 3}, land=("B",))
    doc["reading"]["must_land"][0]["withhold"] = withhold
    script = {"scenes": [{"scene_id": "S", "beats": [{"beat_id": "beat_B", "kind": kind}]}]}
    told = m.score(doc, script, None, ["A", "B", "C"], [10.0, 6.0, 10.0], [list(before), list(lines), []], **kw)
    return [(round(g["start"], 2), round(g["end"], 2)) for g in told["silent"]]


@pytest.mark.parametrize("withhold", ["배경 음악이 완전히 빠지고 숨소리만 남는다.", "The music drops out; only their breaths are left.", "그 말 앞에 무거운 정적."])
def test_what_the_reading_takes_away_before_the_moment_is_taken_away(withhold):
    assert _held(withhold) == [(9.0, 13.0)]  # two seconds before the line, until it is said


def test_it_does_not_begin_inside_the_line_before():
    assert _held("음악이 사라진다.", before=((5.0, 9.6),)) == [(9.6, 13.0)]


def test_the_shot_s_own_note_comes_first():
    alone = _held("", note="음악이 완전히 사라진 정적 속에서 말한다.")
    assert alone and _held("음악이 사라진다.", note="음악이 완전히 사라진 정적 속에서 말한다.") == alone


@pytest.mark.parametrize("withhold", ["", "그의 얼굴은 보이지 않는다.", "We do not see his face.", "정적을 깨는 발소리."])
def test_what_is_kept_from_the_eye_takes_no_sound_away(withhold):
    assert _held(withhold) == []


def test_a_moment_without_words_is_where_the_clip_has_it():
    assert _held("The music stops.", kind="action", lines=(), heard=[{}, {"moments": [4.0]}, {}]) == [(12.0, 14.0 + m.BRIEF_SEC)]


def test_a_line_nobody_timed_is_not_guessed():
    assert _held("음악이 사라진다.", lines=()) == []


def test_a_clip_split_in_two_keeps_its_events():
    doc = _doc([("0", "S", "피아노 선율."), ("A", "S", DOOR[0]), ("B", "S", "피아노 선율.")], {"S": 3})
    whole = _score(doc, [10.0, 4.0, 10.0], heard=[{}, {"moments": [2.4], "sounds": []}, {}])
    split = m.score(doc, {}, None, ["0", "A", "A", "B"], [10.0, 2.0, 2.0, 10.0], heard=[{}, {"moments": []}, {"moments": [0.4]}, {}])
    assert whole["silent"][0]["start"] == split["silent"][0]["start"] == 12.4


@pytest.mark.asyncio
async def test_the_cut_reads_the_clip_s_own_sound_only_where_the_music_waits_for_it(monkeypatch):
    asked = []

    async def stderr(args):
        asked.append(args[args.index("-i") + 1])
        return "".join(f"lavfi.astats.Overall.RMS_level={x}\n" for x in [-60.0] * 150 + [-12.0] * 5 + [-60.0] * 100)

    monkeypatch.setattr(cut_handler, "_ffmpeg_stderr", stderr)
    doc = _doc([("A", "S", DOOR[0]), ("B", "S", "피아노 선율.")], {"S": 3})
    clips = [video_cut.CutClip("/t/a.mp4", 6.0, True, trim_in=1.0, playback_rate=2.0), video_cut.CutClip("/t/b.mp4", 6.0, True)]
    items = [{"shot_id": "A"}, {"shot_id": "B"}]
    heard = await cut_handler._heard(doc, items, clips, {})
    assert asked == ["/t/a.mp4"] and heard[0]["sounds"] == [(1.0, 48.0)] and heard[1] == {"moments": [], "sounds": []}

    async def broken(args):
        raise RuntimeError("no ffmpeg")

    monkeypatch.setattr(cut_handler, "_ffmpeg_stderr", broken)
    assert (await cut_handler._heard(doc, items, clips, {}))[0]["sounds"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("last_mix", [True, False])
async def test_a_little_of_the_room_stays_in_a_silence_with_the_last_mix(scored, monkeypatch, last_mix):  # noqa: F811
    monkeypatch.setattr(rc3_sound.get_settings(), "rc4_final_mix_enabled", last_mix)
    told, ids = _score(DOC, SECONDS), [s[0] for s in SHOTS]
    plan = {"scenes": [{**PLAN["scenes"][0], "shot_ids": ids}]}
    layers, _ = await rc3_sound.lay_sound(
        job=None, project_id="p1", plan=plan, shot_ids=ids, durations=SECONDS, tmpdir=scored.tmp,
        pieces=told["pieces"], silent=told["silent"], shared=told["identity"])
    rooms = [x for x in layers if x.kind == "room"]
    assert len(rooms) == (2 if last_mix else 0) and all(x.loop and x.start < 15.1 or x.start < 25.1 for x in rooms)
    beds = sorted((x.start, x.start + x.length) for x in layers if x.loop)
    assert not last_mix or all(b >= c for (_, b), (c, _) in zip(beds, beds[1:], strict=False))  # nowhere nothing


# --- off and on in the jobs ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_cut_is_scored_by_sections_only_with_the_switch(monkeypatch, on):
    cut_env, seen = _cut(monkeypatch, True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_music_sections_enabled", on)
    await _told(cut_env)
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert ("shared" in seen[0]) == on
    assert cut_env.runs.cut()["soundBed"]["story"]["version"] == (m.VERSION if on else base.VERSION)


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_hand_made_track_stops_as_the_note_says_only_with_the_switch(monkeypatch, on):
    cut_env, _ = _cut(monkeypatch, True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_music_sections_enabled", on)
    await _told(cut_env)
    cut_env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/music/trk-1.mp3"}}
    job = cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")])
    job.rc3_cut_music = {"track_id": "trk-1", "muted_shot_ids": []}
    cut_env.install(job)
    beds, real = [], video_cut.music_mix_args
    monkeypatch.setattr(video_cut, "music_mix_args", lambda *a, **k: (beds.append(a[3]), real(*a, **k))[1])
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert beds and {len(gap) for b in beds for gap in b.silent} == ({4} if on else {2})
    assert {b.duck_gain for b in beds} == {video_cut.CLIP_DUCK_GAIN if on else video_cut.DUCK_GAIN}


@pytest.mark.asyncio
async def test_a_track_made_by_hand_knows_the_lines_and_is_not_bought_for_a_silent_story(env, monkeypatch):  # noqa: F811
    from app.workers.handlers import rc3_music_generation as handler

    plans, doc = [], _doc([("A1", "A", "나린의 외침 뒤, 낮은 현음이 깔리기 시작한다."), ("A2", "A", "발소리.")], {"A": 4})

    async def compose(prompt, length_sec, api_key, **plan):
        plans.append(plan["composition_plan"])
        return b"mp3"

    async def get_direction(*ids):
        return doc

    async def list_clips(*ids):
        return [{"shotId": "A1", "dialogueTiming": [{"startSec": 1.0, "endSec": 7.0}]}]

    monkeypatch.setattr(handler, "_compose", compose)
    env.runs.get_direction, env.runs.list_clips = get_direction, list_clips
    env.settings.rc4_story_music_enabled = env.settings.rc4_music_sections_enabled = True
    env.job.rc3_music_length_sec = 20
    env.job.rc3_music_shots = [{"shot_id": "A1", "sec": 14.0}, {"shot_id": "A2", "sec": 6.0}]
    await handler.process_rc3_music(env.job.id)
    assert env.briefs == [] and [c["duration_ms"] for c in plans[0]["chunks"]][0] == 7000  # the first line's end
    assert "low sustained strings" in plans[0]["chunks"][1]["positive_styles"]

    doc["direction"]["shots"] = _doc([("A1", "A", "No music."), ("A2", "A", "음악은 없다.")], {"A": 4})["direction"]["shots"]
    env.queue.job = env.job
    await handler.process_rc3_music(env.job.id)
    assert len(plans) == 1 and env.briefs == [] and env.runs.track()["status"] == "failed"
    assert "silence" in env.runs.track()["error"]["message"]


# --- Independent review, 2027-01-01 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("note", [
    "The music never stops under the fight.", "The music does not stop.", "The score doesn't drop out here.",
    "음악이 멈추지 않고 계속 흐른다.", "배경 음악은 끊기지 않고 이어진다.", "음악은 없어서는 안 될 만큼 웅장하다."])
def test_a_stop_that_does_not_come_is_no_silence(note):
    read = m.read_shot(note, 8.0, [])
    assert read["silent"] == [] and read["music"]


@pytest.mark.parametrize("note,since,whole", [
    ("The piano stops.", 0.0, False), ("첼로가 뚝 끊긴다.", 0.0, False), ("The strings cut out abruptly.", 0.0, False), ("피아노 소리가 멈춘다.", 0.0, False),
    ("The music fades out.", 4.0, False), ("음악이 멈추지 않더니 뚝 끊긴다.", None, False),
    ("As he finishes, all ambient sound drops away.", None, True)])
def test_an_instrument_that_stops_and_music_that_fades_out_leave_a_silence(note, since, whole):
    (gap,) = m.read_shot(note, 8.0, [])["silent"]
    assert gap["end"] == 8.0 and gap["all"] == whole
    assert since is None or gap["start"] <= max(since, 7.0) and (gap["start"] > 0) == (since > 0)


def test_music_that_fades_out_is_heard_until_it_has():
    read = m.read_shot("낮은 현악음이 서서히 잦아들고, 문이 열리는 소리 뒤로 밤의 침묵이 남는다.", 8.0, [])
    assert read["music"][0]["start"] == 0.0 and read["music"][0]["styles"] == ["low sustained strings"]
    assert 0 < read["silent"][0]["start"] < 8.0 == read["silent"][0]["end"]


@pytest.mark.parametrize("note", [
    "음악실 복도에 발소리만 울린다.", "기타 생활 소음만 들린다.", "코드를 뽑는 소리가 난다.", "마우스 패드를 치는 소리.", "테마파크의 함성이 들린다.",
    "He pads across the floor in socks.", "The bass of the washing machine thumps.", "a resonant, final metallic slam"])
def test_a_thing_that_shares_its_name_with_an_instrument_is_not_music(note):
    assert m.read_shot(note, 8.0, [])["music"] == []


@pytest.mark.parametrize("note,style", [("기타 선율이 흐른다.", "guitar"), ("신스 패드가 낮게 깔린다.", "synth pads"), ("Warm synth pads under the scene.", "synth pads")])
def test_the_instruments_themselves_still_are(note, style):
    assert style in m.read_shot(note, 8.0, [])["music"][0]["styles"]


def test_a_song_shorter_than_the_provider_makes_does_not_play_over_the_next():
    parts = [{"start": 0.0, "length": 3.0, "tension": 3, "moods": [], "dynamics": None, "rest": False, "speech": False}]
    songs = [{"parts": [{"start": 10.0, "end": 11.5, "rest": False}]}, {"parts": [{"start": 11.5, "end": 30.0, "rest": False}]}]
    last = {"start": 10.0, "length": 3.0, "parts": parts}
    m._rings_over(songs, 0, last)
    (span,) = m.spans(last, [])
    assert span["length"] == pytest.approx(1.5 + m.OVER_SEC) and span["fade_out"] == m.OVER_SEC


def test_a_line_after_the_end_of_the_clip_makes_no_silence_backwards_and_a_note_that_is_no_text_none_at_all():
    doc = _doc([("a", "s1", "말이 끝난 뒤 음악이 멈춘다."), ("b", "s1", "")], {"s1": 3})
    doc["direction"]["shots"][1]["audio_intent"] = 7
    found = _score(doc, [6.0, 6.0], [[(1.0, 2.0), (9.0, 11.0)], []])
    assert all(g["end"] > g["start"] for g in found["silent"])


@pytest.mark.parametrize("note", [
    "잔잔한 피아노가 타악기 없이 흐른다", "낮은 현악만 깔리고 드럼은 없다", "피아노가 사라지고 현악이 들어온다", "The drums drop out, leaving a lone cello",
    "피아노가 잔잔히 깔리고 시간이 멈춘 듯 고요하다", "현악이 낮게 깔리고 그의 발걸음이 멈춘다", "음악이 흐르고 그가 걸음을 멈춘다", "첼로가 끊어질 듯 이어진다",
])
def test_one_instrument_or_another_thing_that_stops_does_not_stop_the_music(note):
    read = m.read_shot(note, 6.0)
    assert read["silent"] == [] and read["music"]


@pytest.mark.parametrize("note", ["배경 음악이 서서히 잦아든다", "피아노 선율이 천천히 사라진다", "The music slowly fades out"])
def test_music_that_fades_now_is_heard_first(note):
    read = m.read_shot(note, 6.0)
    assert [g["start"] for g in read["silent"]] == [3.0] and read["music"][0]["start"] == 0.0

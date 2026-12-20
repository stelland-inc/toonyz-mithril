"""Owner review of the first exported episode (2026-12-21, ``rc4_music_per_clip_enabled``): the music was flat. Per clip,
every shot is a part of its own, read with more words, the music is asked to follow the picture, "전혀 없는" stops it, and
it steps back only to half under a line. Offline, $0: nothing is composed."""

import pytest

from app.core import rc4_clip_joins, video_cut
from app.core import rc4_story_music as m
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_sound
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_music_handler import env  # noqa: F401
from tests.test_rc3_sound import sound  # noqa: F401
from tests.test_rc4_story_music import (  # noqa: F401
    DOC,
    NOTES,
    SECONDS,
    SHOTS,
    _cut,
    _told,
    joined,
    laid,
)

SAME = {"direction": {"shots": [
    {"shot_id": "A1", "scene_id": "A", "audio_intent": "잔잔한 현악 선율이 흐른다.", "purpose": "약속을 보여 준다."},
    {"shot_id": "A2", "scene_id": "A", "audio_intent": "잔잔한 현악 선율이 흐른다.", "purpose": "둘이 끌어안는다."},
    {"shot_id": "A3", "scene_id": "A", "audio_intent": "옷자락이 스치며 확 끌어안는다. 백은호의 속삭임.",
     "purpose": "나린이 그 자리에서 굳는다."},
    {"shot_id": "A4", "scene_id": "A", "audio_intent": "배경 음악이 전혀 없는 팽팽한 정적 속에 단호한 목소리."}]},
    "reading": {"scenes": [{"scene_id": "A", "tension": 5}]}}
IDS, LENGTHS = ["A1", "A2", "A3", "A4"], [5.0, 4.0, 6.0, 5.0]


@pytest.fixture
def alone(monkeypatch):
    """One scene: nothing goes on from another."""
    monkeypatch.setattr(rc4_clip_joins, "going_on", lambda *a: {})


# --- off: what it was ---------------------------------------------------------------------------------------------------


def test_off_every_reader_gives_what_it_gave(joined):  # noqa: F811
    assert m.notes(DOC) == m.notes(DOC, False) and m.notes(SAME) == m.notes(SAME, clip=False)
    assert laid() == laid(clip=False) and laid(whole=True) == laid(whole=True, clip=False)
    for piece in laid():
        assert m.composition(piece) == m.composition(piece, None, False)
    assert m.silence(SAME["direction"]["shots"][3]["audio_intent"]) is None  # as before: "전혀" was not read
    assert m.moods("옷자락이 확 끌어안는다. 속삭임.", "굳는다", "위협") == []


# --- per clip: the words ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "style"), [
    ("긴장감이 서서히 고조되는 낮은 현음", "builds slowly"), ("the strings swell", "builds slowly"),
    ("가슴팍에 쿵 부딪히는 소리", "a sudden sharp accent"), ("a door slams", "a sudden sharp accent"),
    ("심장 소리처럼", "a soft heartbeat pulse"), ("a faint heartbeat", "a soft heartbeat pulse"),
    ("귓가에 울리는 속삭임", "intimate and hushed"), ("a whisper", "intimate and hushed"),
    ("그 자리에서 뻣뻣하게 굳는다", "shocked, breath held"), ("she gasps", "shocked, breath held"),
    ("격앙된 목소리", "angry and sharp"), ("an angry reply", "angry and sharp"),
    ("단호한 경고", "resolute and firm"), ("she answers firmly", "resolute and firm"),
    ("즉각적인 위협으로 급변", "menacing"), ("a threat hangs", "menacing"),
    ("어린 시절의 꿈", "nostalgic"), ("a nostalgic glow", "nostalgic"),
    ("더듬거리는 되묻기", "bewildered"), ("she is confused", "bewildered"),
])
def test_the_per_clip_words_are_read_in_korean_and_english(text, style):
    assert style in m.moods(text, clip=True) and style not in m.moods(text)


def test_a_shot_is_read_from_its_note_its_beat_and_the_last_two_words_of_its_purpose():
    assert m.moods("새소리", "", "어린 시절, 위협, 단호, 격앙", clip=True) == ["resolute and firm", "angry and sharp"]
    assert m.moods("잔잔한 현악 선율", "단호한 경고", clip=True) == ["gentle", "soft strings", "resolute and firm", "menacing"]
    # What the note says goes away is not heard.
    assert "a sudden sharp accent" not in m.moods("쿵 하던 소리가 사라진다.", clip=True)


def test_no_background_music_at_all_stops_it_per_clip():
    note = SAME["direction"]["shots"][3]["audio_intent"]
    assert m.silence(note, clip=True) == ("shot", False) and m.silence(note) is None
    for adverb in ("전혀", "하나도", "일절", "아예"):
        assert m.silence(f"배경 음악이 {adverb} 없다.", clip=True) == ("shot", False)
    assert m.silence("음악이 계속 흐른다.", clip=True) is None
    said = m.notes(SAME, clip=True)
    assert said["A4"]["silence"] == ("shot", False) and m.notes(SAME)["A4"]["silence"] is None
    assert [g["shot"] for g in m.silences(said, IDS, LENGTHS)] == ["A4"]


# --- per clip: the parts --------------------------------------------------------------------------------------------------


def test_every_shot_is_a_part_of_its_own_even_where_nothing_changes(alone):
    (piece,) = m.pieces(SAME, {}, None, IDS, LENGTHS, whole=True, clip=True)
    assert [(p["shot"], p["start"], p["length"]) for p in piece["parts"]] == [
        ("A1", 0, 5), ("A2", 5, 4), ("A3", 9, 6), ("A4", 15, 5)]
    assert piece["parts"][0]["moods"] == piece["parts"][1]["moods"]
    (before,) = m.pieces(SAME, {}, None, IDS, LENGTHS, whole=True)
    assert [p["length"] for p in before["parts"]] == [15, 5]  # off: A3's note names no music, so it goes on as A1's


def test_a_clip_split_in_two_stays_one_part_and_a_short_part_still_joins_its_neighbour(alone):
    (piece,) = m.pieces(SAME, {}, None, ["A1", "A1", "A2", "A3"], [2.0, 3.0, 2.0, 6.0], whole=True, clip=True)
    assert [(p["shot"], p["length"]) for p in piece["parts"]] == [("A1", 7), ("A3", 6)]


# --- per clip: what the provider is asked -------------------------------------------------------------------------------


def _plan(**kw):
    (piece,) = m.pieces(SAME, {}, None, IDS, LENGTHS, whole=True, clip=True)
    return m.composition(piece, 20, clip=True, **kw)["chunks"]


def test_each_part_comes_first_with_its_own_words_and_how_it_turns(alone):
    chunks = _plan()
    assert [c["duration_ms"] for c in chunks] == [5000, 4000, 6000, 5000, 5000]
    styles = [c["positive_styles"] for c in chunks[:4]]
    assert [s[: len(s) - 4] for s in styles] == [
        ["gentle", "soft strings", "opens the piece"],
        ["gentle", "soft strings", "a new shot: the same feeling, a new phrase"],
        ["a sudden sharp accent", "intimate and hushed", "shocked, breath held", "a new shot: the music turns with it"],
        ["tense", "resolute and firm", "a new shot: the music turns with it"]]
    for c in chunks:
        assert "sparse, low in the mix, leaves room for spoken dialogue" not in c["positive_styles"]
        assert not any("the same theme goes on" == s for s in c["positive_styles"])
    for c in chunks[:4]:
        assert c["positive_styles"][-4:] == [m.TENSION[5][1], *m.ALWAYS_CLIP] and c["negative_styles"] == [*m.NEVER, *m.FLAT]
    assert chunks[-1]["positive_styles"][:3] == list(m.ALWAYS_CLIP) and chunks[-1]["negative_styles"] == [*m.NEVER, *m.NO_END]


@pytest.mark.parametrize(("before", "now", "said"), [
    (None, {"tension": 3, "moods": []}, "opens the piece"),
    ({"tension": 3, "moods": []}, {"tension": 5, "moods": []}, "the theme grows more intense"),
    ({"tension": 5, "moods": []}, {"tension": 2, "moods": []}, "the theme eases back"),
    ({"tension": 5, "moods": ["tense"]}, {"tension": 5, "moods": ["menacing"]}, "a new shot: the music turns with it"),
    ({"tension": 5, "moods": ["tense"]}, {"tension": 5, "moods": ["tense"]}, "a new shot: the same feeling, a new phrase"),
])
def test_how_a_part_comes_in(before, now, said):
    assert m._turn(before, now) == said


def test_a_part_longer_than_the_provider_makes_goes_on_and_develops():
    piece = {"start": 0, "length": 130.0, "parts": [{"start": 0, "length": 130.0, "tension": 4, "moods": ["tense"], "shot": "X"}]}
    chunks = m.composition(piece, clip=True)["chunks"]
    assert [c["positive_styles"][1] for c in chunks[:2]] == ["opens the piece", "it goes on and develops"]
    assert sum(c["duration_ms"] for c in chunks[:2]) == 130000


# --- the mix ----------------------------------------------------------------------------------------------------------------


def test_under_a_line_the_track_steps_back_to_half_per_clip():
    assert video_cut.MusicBed("p", 10.0).duck_gain == video_cut.DUCK_GAIN == 0.25
    old = video_cut.music_envelope([10.0], [[(2.0, 4.0)]], [], 10.0)
    assert old == video_cut.music_envelope([10.0], [[(2.0, 4.0)]], [], 10.0, None, video_cut.DUCK_GAIN)
    new = video_cut.music_envelope([10.0], [[(2.0, 4.0)]], [], 10.0, None, video_cut.CLIP_DUCK_GAIN)
    assert "*(1-0.75*" in old and "*(1-0.5*" in new


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_cut_reads_the_story_per_clip_and_ducks_less_only_with_the_switch(monkeypatch, on):
    cut_env, seen = _cut(monkeypatch, True)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_music_per_clip_enabled", on)
    await _told(cut_env)
    cut_env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/music/trk-1.mp3"}}
    job = cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")])
    job.rc3_cut_music = {"track_id": "trk-1", "muted_shot_ids": []}
    cut_env.install(job)
    beds, read = [], []
    real_args, real_notes = video_cut.music_mix_args, m.notes
    monkeypatch.setattr(video_cut, "music_mix_args", lambda *a, **k: (beds.append(a[3]), real_args(*a, **k))[1])
    monkeypatch.setattr(m, "notes", lambda doc, *a, **k: (read.append((a, k)), real_notes(doc, *a, **k))[1])
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert {b.duck_gain for b in beds} == {video_cut.CLIP_DUCK_GAIN if on else video_cut.DUCK_GAIN}
    assert read and all(bool(a and a[0]) or k.get("clip", False) for a, k in read) == on
    assert all(not (a and a[0]) and not k.get("clip") for a, k in read) == (not on)
    if seen:
        assert all("shot" in p for piece in seen[0]["pieces"] for p in piece["parts"]) == on


@pytest.mark.asyncio
async def test_a_track_made_by_hand_is_one_part_per_clip_with_the_switch(env, alone, monkeypatch):  # noqa: F811
    from app.workers.handlers import rc3_music_generation as handler

    plans = []

    async def compose(prompt, length_sec, api_key, **plan):
        plans.append(plan)
        return b"mp3"

    async def get_direction(*ids):
        return SAME

    monkeypatch.setattr(handler, "_compose", compose)
    env.runs.get_direction = get_direction
    env.settings.rc4_story_music_enabled = True
    env.job.rc3_music_length_sec = 20
    env.job.rc3_music_shots = [{"shot_id": s, "sec": x} for s, x in zip(IDS, LENGTHS, strict=True)]
    for on, parts in ((True, 4), (False, 2)):
        env.settings.rc4_music_per_clip_enabled = on
        plans.clear()
        await handler.process_rc3_music(env.job.id)
        chunks = plans[0]["composition_plan"]["chunks"]
        assert len(chunks) == parts + 1
        assert (m.ALWAYS_CLIP[0] in chunks[0]["positive_styles"]) == on


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_sound_beds_music_is_asked_per_clip_with_the_switch(sound, monkeypatch, on):  # noqa: F811
    scores = []

    async def render_score(plan, api_key):
        scores.append(plan)
        return b"SCORE"

    monkeypatch.setattr(rc3_sound, "render_score", render_score)
    monkeypatch.setattr(rc3_sound.get_settings(), "rc4_music_per_clip_enabled", on)
    piece = {"start": 0, "length": 9.0, "parts": [{"start": 0, "length": 9.0, "tension": 4, "moods": ["tense"]}]}
    plan = {"scenes": [{"scene_id": "A", "shot_ids": ["A1"], "foley": [], "ambience": {"key": "k", "prompt": "room"},
                        "music": {"prompt": "x"}}]}
    await rc3_sound.lay_sound(job=None, project_id="p1", plan=plan, shot_ids=["A1"], durations=[9.0], tmpdir=sound.tmp,
                              pieces=[piece], silent=[])
    assert scores == [m.composition(piece, clip=on)]


def test_the_mixer_lays_the_track_at_the_step_back_it_is_given():
    def chains(gain):
        bed, mix = video_cut._music_chains(1, [10.0], [[(2.0, 4.0)]], video_cut.MusicBed("p", 10.0, duck_gain=gain), False)
        return f"{bed};{mix}"

    assert "*(1-0.5*" in chains(video_cut.CLIP_DUCK_GAIN) and "*(1-0.75*" in chains(video_cut.DUCK_GAIN)

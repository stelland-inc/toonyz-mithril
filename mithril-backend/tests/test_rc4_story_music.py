"""Step 6 story audit, part 3 (``rc4_story_music_enabled``): the music follows the approved story, and is silent where its
sound notes say so. Offline, $0: nothing is composed."""

import json
from types import SimpleNamespace

import pytest

from app.core import rc3_music, rc3_scene_graph, rc4_clip_joins, video_cut
from app.core import rc4_story_music as m
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_sound
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_music_handler import env  # noqa: F401
from tests.test_rc3_sound import _cut_env, sound  # noqa: F401

NOTES = {"A1": "잔잔한 현악 선율이 흐른다.", "A2": "새소리가 들린다.", "B1": "경쾌하던 배경음이 뚝 끊긴다.",
         "B2": "낮게 깔리는 저음. 문이 열리는 순간 모든 소리가 끊긴다.", "C1": "멀리서 종이 울린다."}
DOC = {
    "direction": {"shots": [
        {"shot_id": s, "scene_id": s[0], "audio_intent": NOTES[s], "primary_beat_ids": [f"beat_{s}"]} for s in NOTES]},
    "reading": {"scenes": [{"scene_id": "A", "tension": 1}, {"scene_id": "B", "tension": 4}, {"scene_id": "C", "tension": 5}],
                "must_land": [{"beat_id": "beat_B2", "effect": "편안함이 팽팽한 긴장으로 바뀐다"}]},
}
SHOTS, SECONDS = list(NOTES), [6.0, 4.0, 4.0, 8.0, 5.0]


@pytest.fixture
def joined(monkeypatch):
    """B goes straight on from A; C is another time and place."""
    monkeypatch.setattr(rc4_clip_joins, "going_on", lambda *a: {"A2": "A1", "B1": "A2", "B2": "B1"})


def laid(shots=SHOTS, seconds=SECONDS, doc=DOC, **kw):
    return m.pieces(doc, {}, None, shots, seconds, **kw)


# --- reading the notes ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("note", "said"), [
    ("잔잔한 배경음이 멎고, 저음의 울림만 남는다", ["very low sustained drone"]),  # what stops is not heard
    ("The gentle strings stop and a low rumble begins", ["very low sustained drone"]),
    ("긴장감이 끊김 없이 이어지는 현악", ["tense", "soft strings"]),
    ("발소리와 문소리", []),
    ("", []),
])
def test_a_note_gives_the_styles_of_what_is_heard(note, said):
    assert m.moods(note) == said


def test_the_effect_gives_what_the_feeling_turns_into():
    assert m.moods("", "warm and gentle comfort turns to dread and a chilling tension") == ["cold and uneasy", "tense"]


@pytest.mark.parametrize(("note", "where"), [
    ("배경음이 완전히 멈춘 상태에서 숨소리만 들린다", ("shot", True)),
    ("배경 음악 없이 두 사람의 대화만 이어진다", ("shot", False)),
    ("No music; only rain on the window.", ("shot", False)),
    ("문이 열리고 발소리가 다가온다. 마지막에 모든 소리가 뚝 끊긴다", ("end", True)),
    ("앞의 리듬이 완전히 빠져 정적에 가까운 가운데 무거운 저음이 깔린다", None),  # something else is heard instead
    ("음악이 끊긴 뒤 새로운 선율이 시작된다", None),
    ("목소리가 뚝 끊긴다", None),  # a voice that stops is not the music
    ("음악이 끊김 없이 흐른다", None),
    # something else stops, or is not there (review, 2026-12-19)
    ("음악만 흐르고 대사는 없다", None),
    ("배경음만 남고 대사가 없다", None),
    ("잔잔한 음악이 깔리고 발소리가 멎는다", None),
    ("음악이 시작되며 대화가 끊긴다", None),
    ("음악이 흐르는 동안 발소리가 사라진다", None),
    ("음악에 가사 없이 잔잔하게", None),
    ("배경음 속에서 시계 소리가 멈춘다", None),
    ("music rises; the rain stops", None),
    ("The music plays on while her footsteps stop.", None),
    ("The music suddenly stops.", ("shot", False)),
    ("배경 소리가 서서히 사라진다", ("shot", True)),
    ("The music never ends, without a break.", None),
    ("현악이 흐른다", None),
])
def test_a_note_says_where_the_music_stops(note, where):
    assert m.silence(note) == where


def test_a_direction_without_tensions_keeps_the_music_it_had(joined):
    for reading in (None, {}, {"scenes": []}, {"scenes": [{"scene_id": "A", "tension": 1}]},
                    {"scenes": [{"scene_id": s, "tension": True} for s in "ABC"]}):
        assert m.notes({**DOC, "reading": reading}) == {} and laid(doc={**DOC, "reading": reading}) is None


# --- the pieces -------------------------------------------------------------------------------------------------------


def test_one_piece_runs_as_long_as_the_moment_does_and_changes_with_the_tension(joined):
    first, second = laid()
    assert (first["start"], first["length"], second["start"], second["length"]) == (0, 22, 22, 5)
    assert [(p["start"], p["length"], p["tension"], p["moods"]) for p in first["parts"]] == [
        (0, 10, 1, ["gentle", "soft strings"]),  # the second shot's note names no music: it goes on
        (10, 4, 4, []), (14, 8, 4, ["very low sustained drone", "tense"])]
    assert [(p["tension"], p["moods"]) for p in second["parts"]] == [(5, [])]


def test_a_clip_outside_the_direction_ends_the_piece_and_the_next_begins_its_own(joined):
    one, two = laid(["A1", "X", "A2"], [5.0, 3.0, 5.0])
    assert (one["start"], one["length"], two["start"], two["length"]) == (0, 5, 8, 5)


def test_parts_the_provider_cannot_make_join_their_neighbour(joined):
    piece = laid(["A1", "B1", "B2"], [8.0, 1.5, 6.0])[0]
    assert [(p["start"], p["length"], p["tension"]) for p in piece["parts"]] == [(0, 9.5, 1), (9.5, 6.0, 4)]
    chunks = m.composition(piece)["chunks"]
    assert [c["duration_ms"] for c in chunks] == [9500, 6500, 5000]  # ends on a whole second and 5 s more; the mix cuts it
    many = {"start": 0, "length": 160.0, "parts": m._merge_short(
        [{"start": i * 4.0, "length": 4.0, "tension": i % 5 + 1, "moods": []} for i in range(40)])}
    assert len(many["parts"]) == m.MAX_PARTS and m.length_sec(m.composition(many)) == 165  # no part left: the last is longer
    long = {"start": 0, "length": 250.0, "parts": [{"start": 0, "length": 250.0, "tension": 2, "moods": []}]}
    assert [c["duration_ms"] for c in m.composition(long)["chunks"]] == [83333, 83333, 83334, 5000]
    mixed = m._merge_short([{"start": 0, "length": 130.0, "tension": 1, "moods": []}] + [
        {"start": 130 + i * 10.0, "length": 10.0, "tension": i % 5 + 1, "moods": []} for i in range(29)])
    assert len(m.composition({"start": 0, "length": 420.0, "parts": mixed})["chunks"]) <= m.MAX_PARTS  # 130 s takes two
    whole = {"start": 0, "length": 599.998, "parts": [{"start": 0, "length": 599.998, "tension": 2, "moods": []}]}
    assert m.length_sec(m.composition(whole)) == m.MAX_PIECE_SEC
    short = {"start": 0, "length": 1.0, "parts": [{"start": 0, "length": 1.0, "tension": 2, "moods": []}]}
    assert m.length_sec(m.composition(short)) == 8


def test_a_small_trim_does_not_buy_the_piece_again(joined):
    assert m.composition(laid()[0]) == m.composition(laid(seconds=[6.0, 4.0, 3.9, 7.9, 5.0])[0])


def test_the_provider_is_given_the_storys_parts_and_nothing_of_the_note(joined):
    chunks = m.composition(laid()[0])["chunks"]
    assert [c["text"] for c in chunks] == ["[Calm]", "[High tension]", "[High tension]", "[High tension]"]
    # The close a track comes to by itself falls in the last part, past what is heard.
    assert "the piece is not over" in chunks[-1]["positive_styles"][-1] and "fade out" in chunks[-1]["negative_styles"]
    assert "the same theme grows more intense" in chunks[1]["positive_styles"]
    assert all({"vocals", "lyrics"} <= set(c["negative_styles"]) for c in chunks)
    assert json.dumps(chunks, ensure_ascii=False).isascii()


def test_the_music_stops_where_the_notes_say_and_comes_back_in_its_place(joined):
    silent = m.silences(m.notes(DOC), SHOTS, SECONDS)
    assert [(g["shot"], g["start"], round(g["end"], 3), g["all"]) for g in silent] == [("B1", 10, 14, True), ("B2", 21.4, 22, True)]
    first = laid()[0]
    assert m.spans(first, silent) == [
        {"start": 0, "length": 10, "from": 0, "fade": m.HARD_FADE_SEC}, {"start": 14, "length": 7.4, "from": 14, "fade": m.HARD_FADE_SEC}]
    assert m.spans(first, []) == [{"start": 0, "length": 22, "from": 0, "fade": None}]


def test_a_split_clip_is_cut_off_once_at_its_very_end():
    silent = m.silences(m.notes(DOC), ["B2", "B2"], [3.0, 5.0])
    assert [(round(g["start"], 3), g["end"]) for g in silent] == [(7.4, 8)]


# --- laying it --------------------------------------------------------------------------------------------------------


@pytest.fixture
def scored(sound, monkeypatch):  # noqa: F811
    sound.scores = []

    async def render_score(plan, api_key):
        sound.scores.append(plan)
        return b"SCORE"

    monkeypatch.setattr(rc3_sound, "render_score", render_score)
    return sound


PLAN = {"scenes": [{"scene_id": "A", "shot_ids": SHOTS, "foley": [], "ambience": {"key": "k", "prompt": "room"},
                    "music": {"prompt": "the old cue"}}]}


@pytest.mark.asyncio
async def test_the_pieces_are_laid_in_place_of_the_cues_once_each_and_the_silence_takes_the_ambience_too(scored, joined):
    pieces, silent = laid(), m.silences(m.notes(DOC), SHOTS, SECONDS)
    ask = dict(job=None, project_id="p1", plan=PLAN, shot_ids=SHOTS, durations=SECONDS, tmpdir=scored.tmp, pieces=pieces, silent=silent)
    layers, report = await rc3_sound.lay_sound(**ask)
    assert scored.music == [] and [m.length_sec(p) for p in scored.scores] == [27, 10]
    assert [(x.start, x.length, x.source_start) for x in layers if x.music] == [(0, 10, 0), (14, 7.4, 14), (22, 5, 0)]
    assert [(x.start, x.length) for x in layers if x.loop] == [(0, 10), (14, 7.4), (22, 5)]
    assert report["music"] == 2 and report["rendered"] == 3
    _, again = await rc3_sound.lay_sound(**ask)
    assert (again["rendered"], again["reused"]) == (0, 3) and len(scored.scores) == 2
    # A piece that is silent from its start to its end is not bought.
    quiet = [{"shot": "C1", "start": 22.0, "end": 27.0, "all": True}]
    layers, report = await rc3_sound.lay_sound(**{**ask, "silent": quiet})
    assert report["music"] == 2 and [x.start for x in layers if x.music] == [0]
    # Without staged scenes there is no ambience, and the music is laid all the same.
    layers, report = await rc3_sound.lay_sound(**{**ask, "plan": None})
    assert report["beds"] == 0 and len(layers) == 3
    # A track made by hand owns the cut's music; the ambience still stops where the story says.
    layers, report = await rc3_sound.lay_sound(**{**ask, "music": False})
    assert not any(x.music for x in layers) and len(layers) == 3 and report["musicSkipped"]["cues"] == 2


def test_the_request_is_a_composition_plan(monkeypatch):
    import asyncio

    sent = []

    async def post(path, body, api_key):
        sent.append((path, body))
        return b"mp3"

    monkeypatch.setattr(rc3_sound, "_post", post)
    plan = m.composition({"start": 0, "length": 5.0, "parts": [{"start": 0, "length": 5.0, "tension": 5, "moods": ["tense"]}]})
    assert asyncio.run(rc3_sound.render_score(plan, "k")) == b"mp3"
    assert sent == [("/music", {"composition_plan": plan, "model_id": "music_v2_5"})]
    assert rc3_music.compose_body("x", 12, plan) == {"composition_plan": plan, "model_id": "music_v2_5"}
    assert rc3_sound.cache_key("p", "score", "x", 5) != rc3_sound.cache_key("p", "music", "x", 5)


def _cut(monkeypatch, on: bool):
    cut_env = _cut_env(monkeypatch)
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc4_story_music_enabled", on)
    seen = []

    async def lay_sound(**kwargs):
        seen.append(kwargs)
        return [video_cut.SoundLayer("/tmp/a.mp3", 0.0, 5.0, 0.1)], {"beds": 1, "music": 0}

    monkeypatch.setattr(cut_handler.rc3_sound, "lay_sound", lay_sound)
    return cut_env, seen


async def _told(cut_env):
    doc = await cut_env.runs.get_direction()
    shots = [{**s, "audio_intent": NOTES["B1"]} for s in doc["direction"]["shots"]]
    scenes = [{"scene_id": s, "tension": 4} for s in {x["scene_id"] for x in shots}]
    told = {**doc, "direction": {"shots": shots}, "reading": {"scenes": scenes}}

    async def get_direction(*ids):
        return told

    cut_env.runs.get_direction = get_direction


@pytest.mark.asyncio
async def test_the_cut_hands_over_the_storys_music_only_with_the_switch(monkeypatch):
    cut_env, seen = _cut(monkeypatch, True)
    await _told(cut_env)
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert [p["parts"][0]["tension"] for p in seen[0]["pieces"]] == [4] and [g["shot"] for g in seen[0]["silent"]] == ["SH1", "SH2"]
    story = cut_env.runs.cut()["soundBed"]["story"]
    assert story["version"] == m.VERSION and story["silentShots"] == ["SH1", "SH2"]

    cut_env, seen = _cut(monkeypatch, False)
    await _told(cut_env)
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert "pieces" not in seen[0] and "silent" not in seen[0] and "story" not in cut_env.runs.cut()["soundBed"]


@pytest.mark.asyncio
async def test_a_track_made_by_hand_stops_where_the_story_says(monkeypatch):
    for on in (True, False):
        cut_env, _ = _cut(monkeypatch, on)
        await _told(cut_env)
        cut_env.runs.tracks = {"trk-1": {"status": "completed", "audioKey": "k/music/trk-1.mp3"}}
        job = cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")])
        job.rc3_cut_music = {"track_id": "trk-1", "muted_shot_ids": []}
        cut_env.install(job)
        beds = []
        real = video_cut.music_mix_args
        monkeypatch.setattr(video_cut, "music_mix_args", lambda *a, real=real, beds=beds, **k: (beds.append(a[3]), real(*a, **k))[1])
        await cut_handler.process_rc3_cut("cut-1234567890")
        monkeypatch.setattr(video_cut, "music_mix_args", real)
        assert [len(b.silent) for b in beds] == ([2, 2] if on else [0, 0])
    still = video_cut.music_envelope([10.0], [[]], [], 10.0)
    assert video_cut.music_envelope([10.0], [[]], [], 10.0, []) == still != video_cut.music_envelope([10.0], [[]], [], 10.0, [(2, 4)])


@pytest.mark.asyncio
async def test_unreadable_scene_state_still_stops_the_whole_sound(monkeypatch):
    cut_env, seen = _cut(monkeypatch, True)
    await _told(cut_env)

    def broken(*a, **k):
        raise rc3_scene_graph.StampedGraphError("no reader")

    monkeypatch.setattr(cut_handler.rc3_sound_plan, "sound_plan", broken)
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert seen == [] and cut_env.runs.cut()["soundBed"]["mixed"] is False


# --- a track made by hand ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_track_is_composed_from_the_story_without_a_brief(env, joined, monkeypatch):  # noqa: F811
    from app.workers.handlers import rc3_music_generation as handler

    plans = []

    async def compose(prompt, length_sec, api_key, **plan):
        plans.append((length_sec, plan))
        return b"mp3"

    async def get_direction(*ids):
        return DOC

    monkeypatch.setattr(handler, "_compose", compose)
    env.runs.get_direction = get_direction
    env.settings.rc4_story_music_enabled = True
    env.job.rc3_music_length_sec = 26.4
    env.job.rc3_music_shots = [{"shot_id": s, "sec": x} for s, x in zip(SHOTS, SECONDS, strict=True)]
    await handler.process_rc3_music(env.job.id)
    track = env.runs.track()
    assert track["status"] == "completed" and env.briefs == [] and [p for p, _ in env.bookings] == ["elevenlabs_music"]
    (length, plan), = plans
    assert length == 27 and m.length_sec(plan["composition_plan"]) == 32 and track["lengthSec"] == 27
    assert env.bookings[0][1] == pytest.approx(32 / 60 * env.settings.elevenlabs_music_cost_per_min)  # what was made is what is booked
    assert track["prompt"].startswith("at rest, no tension, gentle, soft strings → high tension")

    # The page sent no timeline, or the direction has no tensions: the brief is asked, as before.
    env.job = SimpleNamespace(**{**vars(env.job), "rc3_music_shots": None})
    env.queue.job = env.job
    plans.clear()
    await handler.process_rc3_music(env.job.id)
    assert len(env.briefs) == 1 and plans == [(27, {})]


def test_a_whole_track_is_one_piece_whatever_lies_in_it(joined):
    (piece,) = laid(["X", "A1", "Y", "C1"], [2.0, 5.0, 3.0, 6.0], whole=True)
    assert (piece["start"], piece["length"]) == (0, 16)
    assert [(p["start"], p["length"], p["tension"]) for p in piece["parts"]] == [(0, 10, 1), (10, 6, 5)]

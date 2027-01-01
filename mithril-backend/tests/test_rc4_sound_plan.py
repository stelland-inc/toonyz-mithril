"""What is heard in every shot (``app/core/rc4_sound_plan.py``; owner, 2026-12-31: "a clap, a slammed door")."""

from __future__ import annotations

import json

import pytest

from app.core import rc3_visual_qa, rc4_clip_sounds, rc4_final_mix, video_cut
from app.core import rc4_music_sections as music
from app.core import rc4_sound_plan as p


def _names(text, deed=False):
    return [k.name for k, _ in p.heard_in(text, deed=deed)]


@pytest.mark.parametrize(("text", "deed", "found"), [
    ("관객들이 일제히 박수를 친다", True, ["applause"]), ("The audience applauds", True, ["applause"]),
    ("손뼉을 짝 마주친다", True, ["clap"]), ("She claps her hands once", True, ["clap"]),
    ("현관문이 쾅 닫힌다", False, ["door_slam"]), ("He slams the front_door", True, ["door_slam"]),
    ("문이 덜컥 열리는 소리", False, ["door_open"]), ("The door clicks shut", False, ["door_close"]),
    ("He slaps her cheek", True, ["slap"]), ("주먹으로 책상을 쾅 내리친다", True, ["table_hit"]),
    ("유리컵을 바닥에 떨어뜨려 깨뜨린다", True, ["glass_break"]), ("급히 내딛는 운동화 소리", False, ["footsteps"]),
    ("발소리와 문을 두드리는 소리", False, ["footsteps", "knock"]),
])
def test_what_sounds_is_read_in_korean_and_english(text, deed, found):
    assert _names(text, deed) == found


@pytest.mark.parametrize(("text", "deed"), [
    ("소리 없이 박수를 친다", True), ("문을 쾅 닫으려 당긴다", True), ("She tries to slam the door", True), ("손뼉을 치듯 웃는다", True),
    ("휴대폰으로 눈을 떨어뜨린다", True), ("꿈의 잔향을 깨뜨리고", False), ("no footsteps", False), ("알람이 멈춘 방", False),
    ("문이 닫히는 소리는 내지 않는다", False), ("백은호의 나지막한 목소리", False), ("문제가 생긴다", False), ("심장이 쿵 내려앉는다", False),
    ("벨소리가 울리지 않는다", False), ("알람은 울리지 않는다", False), ("아무도 박수를 치지 않는다", False), ("아무도 박수를 치지 않는다", True),
    ("문이 닫히지 않는다", False), ("총소리가 아니라", False), ("Nobody applauds", True), ("The door does not slam", False),
    ("He refuses to slam the door", True), ("소문이 거칠게 돈다", False), ("방문객이 부딪힐 듯 온다", True), ("The alarm in his voice", False),
    ("His heart thuds", False),
])
def test_what_is_only_meant_or_gone_is_no_sound(text, deed):
    assert _names(text, deed) == []


@pytest.mark.parametrize(("text", "found"), [
    ("알람이 멈추지 않는다", ["alarm"]), ("The alarm never stops ringing", ["alarm"]), ("He does not look back as footsteps approach", ["footsteps"]),
    ("문이 쾅 닫히고 그는 움직이지 않는다", ["door_slam"]), ("Nobody moves; only footsteps sound", ["footsteps"]), ("창문이 쾅 닫힌다", ["door_slam"]),
])
def test_a_denial_of_something_else_takes_no_sound(text, found):
    assert _names(text) == found


def _levels(length, *loud, floor=-70.0):
    out = [floor] * round(length / p.LEVEL_STEP_SEC)
    for a, b, db in loud:
        for i in range(round(a / p.LEVEL_STEP_SEC), round(b / p.LEVEL_STEP_SEC)):
            out[i] = db
    return out


def _moving(length, *spans):
    return [5.0 if any(a <= i * p.STEP_SEC < b for a, b in spans) else 0.0 for i in range(round(length / p.STEP_SEC))]


def _cue(cues, kind):
    return next(c for c in cues if c["kind"] == kind)


NOTE = "다급한 발소리 뒤에 문이 쾅 닫힌다."


def test_a_blow_is_heard_where_the_clip_sounds_and_what_is_told_before_it_ends_there():
    cues = p.shot(NOTE, 6.0, sounds=[(3.1, 30.0)], levels=_levels(6, (3.1, 3.5, -30)))
    door, steps = _cue(cues, "door_slam"), _cue(cues, "footsteps")
    assert door["start"] == 3.1 and door["known"] and door["there"]
    assert steps["end"] <= 3.1 and steps["known"]


def test_two_blows_never_share_one_sound_and_keep_their_order():
    note = "문이 쾅 닫히고, 컵이 깨지는 소리가 난다."
    cues = p.shot(note, 6.0, sounds=[(2.0, 20.0), (4.0, 35.0)], levels=_levels(6))
    assert _cue(cues, "door_slam")["start"] == 2.0 and _cue(cues, "glass_break")["start"] == 4.0


def test_a_blow_nobody_heard_or_saw_is_not_laid():
    cue = _cue(p.shot(NOTE, 6.0, levels=_levels(6)), "door_slam")
    assert not cue["known"]
    p.decide([{**cue, "index": 0}], -19.0)
    done = [{**cue, "index": 0}]
    p.decide(done, -19.0)
    assert done[0]["do"] == "unsure"


def test_a_silent_clip_gets_the_blow_at_the_second_its_check_gave():
    cue = {**_cue(p.shot(NOTE, 6.0, levels=_levels(6), asked={"door_slam": 3.4}), "door_slam"), "index": 0}
    p.decide([cue], -19.0)
    assert cue["start"] == 3.4 and cue["do"] == "make"


@pytest.mark.parametrize("note", ["문 경첩이 돌아가는 소리 위로 그의 목소리가 울린 뒤, 문이 찰칵 닫힌다.", "Hinges creak under his voice, then the door clicks shut."])
def test_hinges_told_before_a_door_shuts_turn_just_before_it_does(note):
    cues = p.shot(note, 8.0, sounds=[(5.0, 30.0)], levels=_levels(8, (5, 5.4, -30)), motion=_moving(8, (0, 1), (4, 5.4)))
    hinge = _cue(cues, "door_hinge")
    assert (hinge["start"], hinge["end"]) == (4.0, 5.0) and "open" not in hinge["prompt"]
    assert _names("문이 열리는 경첩 소리") == ["door_open", "door_hinge"]
    assert [c["kind"] for c in p.shot("문이 열리는 경첩 소리.", 4.0, levels=_levels(4))] == ["door_open"]


def test_nothing_is_laid_where_the_picture_stands_still():
    note = "이불이 확 젖혀지는 소리가 난다."
    still = p.shot(note, 4.0, levels=_levels(4), motion=_moving(4))
    assert not _cue(still, "bedding")["known"]
    moved = _cue(p.shot(note, 4.0, levels=_levels(4), motion=_moving(4, (2.0, 3.0))), "bedding")
    assert (moved["start"], moved["end"]) == (2.0, 3.0)


def test_the_beginning_of_a_voice_is_no_blow():
    cue = _cue(p.shot("문이 쾅 닫힌다.", 6.0, lines=[(2.0, 4.0)], sounds=[(2.0, 60.0)], levels=_levels(6, (2, 4, -20))), "door_slam")
    assert not cue["known"]


def _doc(*shots):
    return {"direction": {"shots": [{"shot_id": i, "scene_id": "S1", "audio_intent": note, "acting": [{"instruction": a} for a in acts],
                                     "primary_beat_ids": []} for i, note, acts in shots]}}


def _plan(doc, lengths, heard, lines=None, music=()):
    ids = [s["shot_id"] for s in doc["direction"]["shots"]]
    return p.plan(doc, None, ids, lengths, lines or [[]] * len(ids), heard, list(music))


def test_a_sound_the_clip_has_is_made_clear_and_one_it_has_not_is_made():
    doc = _doc(("A", "문이 쾅 닫힌다.", []), ("B", "문이 쾅 닫힌다.", []))
    found = _plan(doc, [4.0, 4.0], [{"levels": _levels(4, (2, 2.5, -30)), "sounds": [(2.0, 40.0)]}, {"levels": _levels(4), "asked": {"door_slam": 1.0}}])
    assert [(c["do"], c["start"]) for c in found["cues"]] == [("lift", 2.0), ("make", 5.0)]
    assert found["cues"][0]["liftDb"] == pytest.approx(11.0)  # to the level of the voices, from -30
    assert [m["start"] for m in p.to_make(found)] == [5.0]


def test_an_alarm_over_a_cut_is_one_sound():
    doc = _doc(("A", "다음 샷의 알람 소리가 먼저 들어온다.", []), ("B", "앞 샷에서 넘어온 알람 소리가 방을 채운다.", []))
    found = _plan(doc, [2.0, 2.0], [{"levels": _levels(2)}, {"levels": _levels(2, (0, 2, -30))}])
    assert [c["do"] for c in found["cues"]] == ["make", "carried"] and found["cues"][0]["end"] > 3.0
    three = _plan(_doc(*((x, "알람 소리가 울린다.", []) for x in "ABC")), [1.5] * 3, [{"levels": _levels(1.5)}] * 3)
    assert [(c["do"], c["end"]) for c in three["cues"]] == [("make", 4.5), ("carried", 3.0), ("carried", 4.5)]


def test_an_alarm_is_not_doubled_nor_lost_at_a_cut():
    doc = _doc(("A", "알람 소리가 울린다.", []), ("B", "알람 소리가 울린다.", []))
    own = _plan(doc, [2.0, 2.0], [{"levels": _levels(2)}, {"levels": _levels(2, (0, 2, -20))}])
    assert [(c["do"], c["end"]) for c in own["cues"]] == [("make", 2.0), ("lift", 4.0)]  # the next clip rings loud itself
    under = _plan(doc, [2.0, 2.0], [{"levels": _levels(2)}, {"levels": _levels(2)}], [[(0.0, 1.8)], []])
    assert [(c["do"], c["start"], c["end"]) for c in under["cues"]] == [("covered", 0.0, 2.0), ("make", 2.0, 4.0)]
    many = _doc(("A", "문이 쾅 닫힌다. 컵이 깨진다. 알람 소리가 울린다.", []), ("B", "알람 소리가 울린다.", []))
    left = _plan(many, [4.0, 2.0], [{"levels": _levels(4), "asked": {"door_slam": 0.5, "glass_break": 1.5}}, {"levels": _levels(2)}])
    assert [c["do"] for c in left["cues"]] == ["make", "make", "left", "make"]


@pytest.mark.parametrize(("note", "deed"), [
    ("모든 소리가 사라진다. 완전한 정적.", "그는 급히 복도를 달려간다."), ("음악도 소음도 없는 완전한 정적.", "그녀를 꽉 끌어안는다."),
    ("Complete silence. No sound at all.", "He sprints out."), ("Dead silence.", "The audience applauds."),
])
def test_a_silence_the_note_asks_for_is_not_filled(note, deed):
    found = _plan(_doc(("A", note, [deed])), [6.0], [{"levels": _levels(6)}])
    assert [c["do"] for c in found["cues"]] == ["hushed"] and p.to_make(found) == []


def test_what_the_note_names_in_its_silence_is_heard_and_what_came_before_ends_there():
    only = _plan(_doc(("A", "완전한 정적 속에 발소리만 울린다.", [])), [6.0], [{"levels": _levels(6)}])
    assert [m["kind"] for m in p.to_make(only)] == ["footsteps"]
    cut_off = _plan(_doc(("A", "알람이 울린다. 모든 소리가 뚝 끊긴다.", [])), [6.0], [{"levels": _levels(6)}])
    assert p.to_make(cut_off)[0]["length"] < 3.0
    score = _plan(_doc(("A", "음악이 멈춘다.", ["그는 급히 복도를 달려간다."])), [6.0], [{"levels": _levels(6)}])
    assert [m["kind"] for m in p.to_make(score)] == ["running"]  # only the music is to be still


def test_a_shot_gets_few_made_sounds_and_a_muted_clip_none():
    note = "발소리가 난다. 종이 넘기는 소리가 난다. 의자 끄는 소리가 난다."
    found = _plan(_doc(("A", note, [])), [9.0], [{"levels": _levels(9)}])
    assert sum(c["do"] == "make" for c in found["cues"]) == p.MADE_IN_SHOT
    assert _plan(_doc(("A", note, [])), [9.0], [{"muted": True}])["cues"] == []


def test_a_clip_split_in_two_is_told_once():
    doc = _doc(("A", "문이 쾅 닫힌다.", []))
    found = p.plan(doc, None, ["A", "A"], [2.0, 2.0], [[], []], [{"levels": _levels(2)}, {"levels": _levels(2), "asked": {"door_slam": 1.0}}], [])
    assert [(c["kind"], c["start"]) for c in found["cues"]] == [("door_slam", 3.0)]


def test_one_thing_leads_every_moment_and_the_report_can_be_stored():
    doc = _doc(("A", "문이 쾅 닫힌다.", []))
    found = _plan(doc, [10.0], [{"levels": _levels(10, (5, 5.5, -30)), "sounds": [(5.0, 40.0)]}], [[(0.0, 2.0)]], [(0.0, 5.0)])
    assert [x["lead"] for x in found["leads"]] == ["voice", "music", "sound", "silence"]
    assert found["leads"][0]["start"] == 0 and found["leads"][-1]["end"] == 10.0
    said = p.report(found)
    json.dumps(said)
    assert said["empty"] and all(isinstance(x, dict) for x in said["empty"])  # Firestore stores no list in a list


def test_a_place_sounds_as_its_notes_say():
    scenes = [{"shot_ids": ["A"], "ambience": {"key": "k", "place": "meadow", "time": "morning"}},
              {"shot_ids": ["B"], "ambience": {"key": "q", "place": "bedroom", "time": "morning"}}]
    told = p.places_of(_doc(("A", "바람 소리와 새소리", []), ("B", "나린의 목소리", [])), scenes)
    assert list(told) == ["k"] and "wind" in told["k"] and "birdsong" in told["k"] and "No music" in told["k"]
    for still in ("No wind, no birds, no traffic. Dead silence.", "빗소리가 그친다", "바람 소리도 새소리도 없다", "그 바람에 넘어진다", "She trains hard"):
        assert p.places([still]) == [], still
    assert p.places(["The wind never stops."]) and p.places(["바람이 분다"])


def test_a_clip_s_sound_is_raised_from_its_first_moment_and_never_over_a_line():
    for since in (2.0 + 1e-9, 2.0, 2.0 - 1e-9):
        steps = rc4_final_mix.lifted([(0.0, -3.0)], [(since, 3.0 + 1e-9, 9.0)], [], 6.0)
        assert [rc4_final_mix.gain_at(steps, t) for t in (1.0, 2.0, 2.9, 3.1)] == [-3.0, 6.0, 6.0, -3.0]
    steps = rc4_final_mix.lifted([(0.0, -3.0)], [(2.0, 4.0, 9.0)], [(2.5, 5.0)], 6.0)
    assert rc4_final_mix.gain_at(steps, 2.1) == 6.0 and rc4_final_mix.gain_at(steps, 2.6) == rc4_final_mix.gain_at(steps, 4.5) == -3.0
    assert rc4_final_mix.lifted([(0.0, 1.0)], [], [], 5.0) == [(0.0, 1.0)]


def test_a_made_sound_lies_at_its_own_level():
    layer = video_cut.SoundLayer("x", 0.0, 1.0, 0.7, kind="made", level=-2.0)
    rows = [(i / 10, -20.0) for i in range(1, 20)]
    assert rc4_final_mix.layer_gain(layer, rows, -16.0) == 2.0
    assert rc4_final_mix.layer_gain(video_cut.SoundLayer("x", 0.0, 1.0, 0.7, kind="effect"), rows, -16.0) == -4.0


def test_a_made_sound_begins_where_its_file_does():
    assert rc4_clip_sounds.onset([-90.0] * 20 + [-15.0] * 5) == pytest.approx(0.38)
    assert rc4_clip_sounds.onset([]) == rc4_clip_sounds.onset([-120.0] * 9) == 0.0
    assert rc4_clip_sounds.parse_motion("\n".join(f"lavfi.signalstats.YDIF={x}" for x in (0, 3, 6, 1, 1))) == [3.0, 1.0]


def test_a_bang_in_the_sound_of_a_place_is_cut_out_and_what_is_steady_or_made_of_moments_stays():
    corridor = _levels(20, (6.0, 6.4, -20), floor=-45.0)
    (_, a), (b, end) = rc4_clip_sounds.steady(corridor)
    assert a == pytest.approx(5.7) and b == pytest.approx(6.7) and end == 20.0
    assert rc4_clip_sounds.steady(_levels(20, floor=-45.0)) is None and rc4_clip_sounds.steady([]) is None
    birds = _levels(20, *((t, t + 0.4, -30) for t in range(20)), floor=-45.0)
    assert rc4_clip_sounds.steady(birds) is None


@pytest.mark.asyncio
async def test_only_the_file_of_a_place_is_made_steady_and_one_that_cannot_be_read_stays(monkeypatch):
    from app.workers.handlers import rc3_cut_generation as handler

    ran = []

    async def stderr(args):
        ran.append(args)
        if "/t/bad.mp3" in args:
            raise RuntimeError("no ffmpeg")
        return _astats(_levels(20, (6.0, 6.4, -20), floor=-45.0))

    monkeypatch.setattr(handler, "_ffmpeg_stderr", stderr)
    bed, bad = (video_cut.SoundLayer(x, 0.0, 9.0, 0.2, loop=True) for x in ("/t/bed.mp3", "/t/bad.mp3"))
    song = video_cut.SoundLayer("/t/song.mp3", 0.0, 9.0, 0.2, music=True)
    out = await handler._steady_places([bed, song, bad, bed], "/t")
    assert [x.path for x in out] == ["/t/steady_0.wav", "/t/song.mp3", "/t/bad.mp3", "/t/steady_0.wav"]
    assert len(ran) == 3 and "acrossfade" in " ".join(ran[1])


def test_the_check_of_a_clip_is_asked_when_and_its_answer_is_no_finding():
    asked = p.questions(_doc(("A", NOTE, [])), "A")
    assert asked == [{"kind": "door_slam", "what": "a door slammed shut hard"}]
    items = rc3_visual_qa.with_sound_questions([], "A", asked)
    said = {"answers": [{"id": items[0]["id"], "answer": "no"}]}
    assert rc3_visual_qa.judge(items, said) == {"level": "ok", "findings": [], "asked": 0, "passed": 0, "unsure": 0, "unanswered": 0}
    check = {"items": items, "answers": [{"id": items[0]["id"], "answer": "yes", "seconds": 2.3}]}
    assert rc3_visual_qa.event_times(check, "sound") == {"A~door_slam": 2.3} and rc3_visual_qa.event_times(check) == {}
    assert rc3_visual_qa.calibration_rows("clip", "A", {"items": items, **said}) == []  # no verdict to check the checker by


def _gap(a, b):
    return {"shot": "x", "start": a, "end": b, "all": False, "out": 0.8, "in": 1.0}


def test_several_short_silences_never_become_one_very_long_one():
    parts = [{"start": 0.0, "end": 60.0, "asked": False}]
    asked = [_gap(10, 15), _gap(21, 28), _gap(33, 36)]
    assert [(g["start"], g["end"]) for g in music._whole(asked, parts, 60.0)] == [(10, 36)]
    assert [(g["start"], g["end"]) for g in music._broken(asked, parts, 60.0, 15.0)] == [(10, 15), (21, 36)]
    assert music._broken([_gap(10, 40)], parts, 60.0, 15.0) == music._whole([_gap(10, 40)], parts, 60.0)  # one a note asks for stays


# --- in the cut -------------------------------------------------------------------------------------------------------


def _astats(levels):
    return "\n".join(f"lavfi.astats.Overall.RMS_level={x}" for x in levels)


def _clip(**more):
    return video_cut.CutClip(**{"path": "/t/a.mp4", "source_duration": 5.0, "has_audio": True, "trim_in": 1.0, "trim_out": 5.0,
                                "level_steps": [(0.0, -4.0)], **more})


SHOT = {"shotId": "A", "videoKey": "k/a", "dialogueTiming": [], "visualQa": {
    "items": [{"id": "s1", "kind": "sound", "event": "A~door_slam", "ask_only": True}], "answers": [{"id": "s1", "answer": "yes", "seconds": 3.0}]}}


@pytest.fixture
def cut(monkeypatch):
    from app.workers.handlers import rc3_cut_generation as handler

    class Runs:
        async def get_direction(self, *ids):
            return _doc(("A", "문이 쾅 닫힌다.", []))

        async def get_run(self, *ids):
            return {}

    async def stderr(args):
        if "signalstats" in " ".join(args):
            return "\n".join("signalstats.YDIF=5.0" for _ in range(120))
        return _astats(handler.levels)

    monkeypatch.setattr(handler, "_ffmpeg_stderr", stderr)
    handler.levels = _levels(5, (3.0, 3.5, -30.0))
    handler.runs = Runs()
    yield handler
    del handler.levels, handler.runs


@pytest.mark.asyncio
async def test_a_clip_is_read_as_the_film_plays_it(cut):
    own = await cut._as_played({"shot_id": "A"}, _clip(), SHOT, {})
    assert own["asked"] == {"door_slam": 2.0} and own["sounds"][0][0] == pytest.approx(2.0)
    assert own["levels"][int(2.2 / p.LEVEL_STEP_SEC)] == -34.0 and len(own["levels"]) == 200 and set(own["motion"]) == {5.0}
    assert "asked" not in await cut._as_played({"shot_id": "A", "video_key": "k/older"}, _clip(), SHOT, {})
    assert await cut._as_played({"shot_id": "A"}, _clip(volume=0), SHOT, {}) == {"muted": True}


async def _planned(cut, clip):
    items = [{"shot_id": "A", "video_key": "k/a"}]
    found = await cut._sound_plan(cut.runs, ("P", "R", "D", "S", "V"), items, [clip], {"A": SHOT}, None, "P", None)
    return found, cut._lifted(found, items, [clip], {"A": SHOT})[0]


@pytest.mark.asyncio
async def test_the_door_the_clip_has_is_made_clear_where_it_sounds(cut):
    found, clip = await _planned(cut, _clip())
    assert [(c["do"], c["start"]) for c in found["cues"]] == [("lift", 2.0)]
    more = found["cues"][0]["liftDb"]
    assert more == p.LIFT_MAX and rc4_final_mix.gain_at(clip.level_steps, 3.1) == -4.0 + more
    assert rc4_final_mix.gain_at(clip.level_steps, 2.5) == rc4_final_mix.gain_at(clip.level_steps, 4.5) == -4.0


@pytest.mark.asyncio
async def test_a_clip_without_the_door_gets_one_at_the_second_its_check_gave(cut):
    cut.levels = _levels(5)
    found, clip = await _planned(cut, _clip())
    assert [(m["start"], m["kind"]) for m in p.to_make(found)] == [(2.0, "door_slam")] and clip == _clip()


@pytest.mark.asyncio
async def test_a_voice_at_a_moment_nobody_knows_is_no_door(cut):
    """The clip speaks, but its lines have no seconds: what is loud in it may be the voice."""
    says = {**SHOT, "spokenLine": "가지 마!"}
    items = [{"shot_id": "A", "video_key": "k/a"}]
    found = await cut._sound_plan(cut.runs, ("P", "R", "D", "S", "V"), items, [_clip()], {"A": says}, None, "P", None)
    assert [c["do"] for c in found["cues"]] == ["covered"] and cut._lifted(found, items, [_clip()], {"A": says}) == [_clip()]


@pytest.mark.asyncio
async def test_a_plan_that_cannot_be_read_leaves_the_sounds_as_they_were(cut):
    cut.runs = None
    assert await cut._sound_plan(cut.runs, ("P", "R", "D", "S", "V"), [{"shot_id": "A"}], [_clip()], {}, None, "P", None) is None


@pytest.mark.asyncio
async def test_a_made_sound_is_bought_once_and_one_that_fails_costs_the_film_nothing(monkeypatch, tmp_path):
    from app.workers.handlers import rc3_sound as sound

    bought, booked = [], []

    async def none(key):
        return None

    async def render(prompt, key, seconds=2.0):
        if "slap" in prompt:
            raise RuntimeError("refused")
        bought.append((prompt, seconds))
        return b"x"

    async def upload(*a, **k):
        return "u"

    async def book(job, provider, cost, **k):
        booked.append(cost)

    monkeypatch.setattr(sound, "_cached", none)
    monkeypatch.setattr(sound, "render_foley", render)
    monkeypatch.setattr(sound.s3, "upload_binary_object", upload)
    monkeypatch.setattr(sound, "book_rc3_cost", book)
    monkeypatch.setattr(sound.cost_ledger, "job_record", lambda *a, **k: None)
    monkeypatch.setattr(sound, "ledger_scope", lambda record: __import__("contextlib").nullcontext())
    monkeypatch.setattr(sound.get_settings(), "elevenlabs_api_key", "test")
    door = {"prompt": "a door", "seconds": 2.0, "start": 1.0, "length": 2.0, "level": -2.0, "kind": "door_slam", "fade": 0.005, "fade_out": 0.4}
    layers, report = await sound.lay_sound(job=None, project_id="P", plan=None, shot_ids=["A"], durations=[9.0], tmpdir=str(tmp_path), effects=[
        door, {**door, "start": 5.0}, {**door, "kind": "slap", "prompt": "a slap"}])
    assert bought == [("a door", 2.0)] and booked == [2.0 * sound.get_settings().rc3_sound_effect_usd_per_sec]
    assert [(x.start, x.kind, x.level) for x in layers] == [(1.0, "made", -2.0), (5.0, "made", -2.0)]
    assert report["effects"] == 2 and report["effectErrors"][0]["kind"] == "slap"

    async def refused(*a, **k):
        raise RuntimeError("no store")

    monkeypatch.setattr(sound.s3, "upload_binary_object", refused)
    layers, _ = await sound.lay_sound(job=None, project_id="P", plan=None, shot_ids=["A"], durations=[9.0], tmpdir=str(tmp_path), effects=[
        {**door, "prompt": "a gate"}])
    assert len(layers) == 1 and len(booked) == 2  # paid for: heard in this film and in the books, though not kept


@pytest.mark.parametrize("off", ["rc4_sound_plan_enabled", "rc4_final_mix_enabled", "rc4_music_sections_enabled", "rc3_sound_bed_enabled"])
def test_the_plan_acts_only_with_what_lays_it(monkeypatch, off):
    from app.workers.handlers import rc3_cut_generation as handler

    for name in ("rc4_sound_plan_enabled", "rc4_final_mix_enabled", "rc4_story_music_enabled", "rc4_music_sections_enabled", "rc3_sound_bed_enabled",
                 "rc3_scene_graph_enabled"):
        monkeypatch.setattr(handler.get_settings(), name, True)
    assert handler._plan_on()
    monkeypatch.setattr(handler.get_settings(), off, False)
    assert not handler._plan_on()


@pytest.mark.parametrize(("text", "found"), [
    ("아무도 없는 복도에 발소리가 울린다", ["footsteps"]), ("아무런 대답 없이 문이 쾅 닫힌다", ["door_slam"]), ("노크 소리에도 대답하지 않는다", ["knock"]),
    ("전화벨을 받지 않는다", ["phone_ring"]), ("알람 소리에 눈을 뜨지 못한다", ["alarm"]), ("Nobody answers the doorbell", ["doorbell"]),
    ("The knock does not wake him", ["knock"]), ("She does not notice the footsteps behind her", ["footsteps"]),
    ("발소리 외에는 아무 소리도 들리지 않는다", ["footsteps"]), ("단검이 바닥에 쨍그랑 떨어진다", ["metal_clatter"]),
])
def test_a_sound_nobody_answers_is_still_a_sound(text, found):
    assert _names(text) == found


@pytest.mark.parametrize("text", ["불어오는 바람 소리", "창밖에는 바람이 분다", "풀잎 스치는 바람 소리"])
def test_wind_is_wind_after_any_word(text):
    assert p.places([text]) and p.places(["빗소리 외에는 아무 소리도 들리지 않는다"]) == ["steady rain"]


@pytest.mark.parametrize(("note", "deed"), [
    ("교실 소음이 사라지고 그의 목소리만 또렷하다.", "문을 쾅 닫는다"), ("모든 소리가 멎었다가 문소리와 함께 다시 돌아온다.", "문을 쾅 닫는다"),
    ("완전한 정적을 깨고 그가 소리친다", "문을 쾅 닫는다"),
])
def test_a_quieter_room_or_a_broken_silence_leaves_the_door(note, deed):
    found = _plan(_doc(("A", note, [deed])), [6.0], [{"levels": _levels(6), "asked": {"door_slam": 2.0}}])
    assert [m["kind"] for m in p.to_make(found)] == ["door_slam"]

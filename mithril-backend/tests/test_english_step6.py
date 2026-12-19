"""Steps 6 and 7 read an English script as they read the Korean one: the same shots, the same music, the same sounds."""

from __future__ import annotations

import pytest

from app.core import (
    rc3_captions,
    rc3_dialogue,
    rc3_duration,
    rc3_vocal_plan,
    rc3_voice_performance,
    rc4_clip_joins,
    rc4_clip_story,
    rc4_story_music,
    video_cut,
)
from app.core.rc3_duration_advice import _BETWEEN, _RANGE

READ = [
    ("_COMES_IN", 'Quickly thrusts his right foot into the closing gap and braces it so that the door cannot close.', True),
    ("_COMES_IN", 'He jams his boot into the gap.', True),
    ("_COMES_IN", 'Wedges his shoe in the door.', True),
    ("_COMES_IN", 'His foot slides into the gap of the door.', True),
    ("_COMES_IN", 'Her hand reaches through the narrow crack of the door.', True),
    ("_COMES_IN", 'Pushes his arm through the half-open front door.', True),
    ("_COMES_IN", '백은호 enters the room.', True),
    ("_COMES_IN", 'Enters the small studio apartment.', True),
    ("_COMES_IN", "Steps into 나린's small room.", True),
    ("_COMES_IN", 'Walks in through the half-open front door.', True),
    ("_COMES_IN", 'Comes back into the kitchen.', True),
    ("_COMES_IN", 'Appears in the doorway.', True),
    ("_COMES_IN", 'Emerges from the shadows.', True),
    ("_COMES_IN", 'Comes around the corner.', True),
    ("_COMES_IN", 'Bursts into the classroom.', True),
    ("_COMES_IN", 'Comes into view.', True),
    ("_COMES_IN", 'Steps into the frame from the left.', True),
    ("_COMES_IN", 'Slips in from the corridor.', True),
    ("_COMES_IN", 'Puts her foot in the door.', True),
    ("_COMES_IN", 'Takes her hand off the door and grips the phone.', False),
    ("_COMES_IN", 'Holds her hands in her pockets by the door.', False),
    ("_COMES_IN", 'Puts his foot in front of the door.', False),
    ("_COMES_IN", 'Stands with her hand in her pocket near the door.', False),
    ("_COMES_IN", 'Steps into her slippers by the door.', False),
    ("_COMES_IN", 'A look of surprise appears on his face.', False),
    ("_COMES_IN", 'Pushes the key into the door lock.', False),
    ("_COMES_IN", 'Leans his shoulder against the door.', False),
    ("_COMES_IN", 'Runs her fingers through her hair in the doorway.', False),
    ("_COMES_IN", 'He comes to a stop in the hall.', False),
    ("_COMES_IN", 'Looks into the room.', False),
    ("_COMES_IN", 'Puts her hand on the door handle.', False),
    ("_COMES_IN", 'Walks out of the room.', False),
    ("_COMES_IN", 'Her voice comes in from the corridor.', False),
    ("_COMES_IN", 'Pushes the door open with his shoulder.', False),
    ("_COMES_IN", 'Slides the letter between the books by the door.', False),
    ("_COMES_IN", 'Runs a hand along the door.', False),
    ("_SOMEBODY", 'A man stands in the hall.', True),
    ("_SOMEBODY", 'Both of them are asleep.', True),
    ("_SOMEBODY", 'The back of her head fills the frame.', True),
    ("_SOMEBODY", 'Her bare feet on the floor.', True),
    ("_SOMEBODY", 'Two hands on a table.', True),
    ("_SOMEBODY", 'The detective waits.', True),
    ("_SOMEBODY", 'Everyone looks up.', True),
    ("_SOMEBODY", 'The empty corridor at eye level.', False),
    ("_SOMEBODY", 'The gap of the front door, beside the shoe cabinet.', False),
    ("_SOMEBODY", 'At the foot of the bed, a phone.', False),
    ("_SOMEBODY", 'The mouth of the alley at night.', False),
    ("_SOMEBODY", 'The left-hand side is dark.', False),
    ("_SOMEBODY", 'The back of the chair by the window.', False),
    ("_SOMEBODY", 'The corridor lies in shadow.', False),
    ("_SOMEBODY", 'The hands of the clock.', False),
    ("_SOMEBODY", 'The half-open front door and the threshold.', False),
    ("_SHUTTING", 'The front door, pushed fast toward its frame, begins to close.', True),
    ("_SHUTTING", 'The door starts closing.', True),
    ("_SHUTTING", 'The heavy door is about to close.', True),
    ("_SHUTTING", 'The front door is being pushed shut.', True),
    ("_SHUTTING", 'The door is slowly shutting.', True),
    ("_SHUTTING", 'The door swings shut.', True),
    ("_SHUTTING", 'The elevator door begins to slide shut.', True),
    ("_SHUTTING", "나린's front door begins to close.", True),
    ("_SHUTTING", 'The door stands open and she begins to close her bag.', False),
    ("_SHUTTING", 'She stands by the door, closing her umbrella.', False),
    ("_SHUTTING", 'The door is closed.', False),
    ("_SHUTTING", 'The door has just stopped closing.', False),
    ("_SHUTTING", 'She stands at the door and begins to close the window.', False),
    ("_SHUTTING", 'The door begins to close her in.', False),
]


@pytest.mark.parametrize(("reader", "text", "found"), READ)
def test_an_english_direction_is_read_whole(reader, text, found):
    assert bool(getattr(rc4_clip_story, reader).search(text)) is found


@pytest.mark.parametrize(
    ("name", "text", "named"),
    [
        ("Boy in the dream", "The grass in the field.", False),
        ("Boy in the dream", "The boy turns.", True),
        ("The Duke of Blackmere", "The hall of the palace.", False),
        ("The Duke of Blackmere", "The Duke waits.", True),
        ("나린", "나린's hand.", True),
        ("Mr. Harlan", "Mr. Cole waits.", False),
    ],
)
def test_a_name_is_not_found_by_its_small_words(name, text, named):
    assert rc4_clip_story._named(text, [name]) is named


@pytest.mark.parametrize(
    ("action", "thing", "taken"),
    [
        ("Quickly pulls out her phone and grips it.", "mobile phone", True),
        ("Gets her phone out of her pocket.", "phone", True),
        ("Puts the phone in her pocket.", "phone", False),
        ("Pulls the phone closer to her ear.", "phone", False),
        ("Takes a letter out of the bag.", "bag", False),
    ],
)
def test_a_thing_taken_out(action, thing, taken):
    assert rc4_clip_story._taken_out(action, [thing]) is taken


@pytest.mark.parametrize(
    ("korean", "english"),
    [
        ("타악 없이 부드러운 피아노가 흐른다.", "Soft piano without percussion."),
        ("드럼 없이 피아노만 잔잔하게 흐른다.", "A gentle piano with no drums."),
        ("긴장감이 풀리고 따뜻한 현악이 깔린다.", "The tension eases and warm strings come in."),
        ("음악이 뚝 끊기고 숨소리만 남는다.", "The music cuts out abruptly and only breathing remains."),
        ("비가 지붕을 두드린다.", "Rain drums on the roof."),
        ("불길한 저음이 깔린다.", "An ominous low bass lies underneath."),
        ("피아노가 멈추고 첼로가 이어진다.", "The piano stops and a cello goes on."),
        ("모든 소리가 사라진다.", "All sounds disappear."),
        ("배경 음악이 멈춘다.", "The background music falls silent."),
        ("음악이 끊긴 뒤 드럼이 시작된다.", "The music stops, then drums begin."),
        ("커튼이 바람에 흔들린다.", "The curtain flutters in the wind."),
    ],
)
def test_a_sound_note_asks_for_the_same_music(korean, english):
    assert set(rc4_story_music.moods(english)) == set(rc4_story_music.moods(korean))
    assert rc4_story_music.silence(english) == rc4_story_music.silence(korean)


@pytest.mark.parametrize(
    ("text", "passed"),
    [
        ("Shortly after", False),
        ("Directly following the previous scene", False),
        ("The same night", False),
        ("The next moment", False),
        ("The next morning", True),
        ("Three days later", True),
        ("A week has passed", True),
        ("An hour after the previous scene", True),
    ],
)
def test_time_passed_between_scenes(text, passed):
    assert bool(rc4_clip_joins._TIME_PASSED.search(rc4_clip_joins._AT_ONCE.sub(" ", text))) is passed


def test_a_contraction_is_one_word_with_either_apostrophe():
    assert len(rc3_duration._LATIN_WORD.findall("I don’t know")) == len(rc3_duration._LATIN_WORD.findall("I don't know")) == 3


def test_a_title_does_not_end_a_sentence():
    assert rc3_voice_performance._SENTENCE.split("Mr. Cole sat down. He sighed.") == ["Mr. Cole sat down.", "He sighed."]


@pytest.mark.parametrize(("text", "sick"), [("She is standing still.", False), ("The painted wall.", False), ("He is ill.", True), ("He is in pain.", True)])
def test_a_condition_is_a_whole_word(text, sick):
    assert bool(rc3_voice_performance.condition_tags(text)) is sick


def test_a_cut_off_line_is_read_before_a_curly_quote():
    assert bool(rc3_dialogue._CUT_OFF.search("But I—”")) == bool(rc3_dialogue._CUT_OFF.search("But I—\""))


def test_latin_captions_have_their_own_width_and_korean_ones_are_as_before():
    assert video_cut._line_chars("I never thought I would see you again.", 28) == 42
    assert video_cut._line_chars("다시는 못 볼 줄 알았어, Arthur.", 28) == 28
    assert video_cut._line_chars("I never thought I would see you again.", 16) == 16
    assert rc3_captions.MAX_CPS_LATIN > 12


def test_whoever_speaks_only_english_gasps_in_english():
    beat = lambda who, text: {"kind": "dialogue", "actor_refs": [who], "text": text}  # noqa: E731
    script = {"scenes": [{"beats": [beat("A", "Who is it?"), beat("A", "…!"), beat("B", "누구세요?"), beat("B", "Okay, fine then."), {"kind": "action", "text": "x", "actor_refs": ["C"]}]}]}
    assert rc3_vocal_plan.spoken_in_english(script) == frozenset({"A"})
    assert rc3_vocal_plan.spoken_in_english(None) == frozenset()
    assert "헉" in rc3_vocal_plan.interjection("gasp", None)
    assert not any("가" <= c <= "힣" for c in rc3_vocal_plan.interjection("gasp", "en"))


def test_the_advised_length_is_read_between_two_numbers():
    assert _BETWEEN.search("It needs between 45 and 52 seconds.").groups() == ("45", "52")
    assert _RANGE.search("45초에서 52초").groups() == ("45", "52")
    assert not _BETWEEN.search("between 2 and 3 people")

"""rc4_compact_prompt: the short single-language Seedance text (research 2026-12-20)."""

from app.core import rc4_compact_prompt as cp

ENGLISH = ("Narin stands on the left. Baek Eunho nods once. Planned shot length: 13 seconds. Dialogue is supplied separately. "
           "In the separate mix, follow her question with a rustle of clothing. No on-screen text.")
LOOK = """LOOK (keep exactly, as on each character's sheet):
Narin: female; hair colour natural dark brown; eyes large; face soft oval; build slightly petite; age about 20 years old; hairstyle half-up with bangs
wearing an ivory cardigan and jeans.
Baek Eunho: male; hair colour silvery grey; build tall; age about 21 years old
wearing a long black trench coat.
Bora: wearing white sneakers."""
STAGING = """STAGING (keep exactly):
In frame: Narin at screen left, inside the entryway, standing.
In frame: Baek Eunho at screen right, in the foreground, standing.
In frame: Bora at screen centre, sitting."""
DOOR = {"name": "Studio Front Door", "look": "Heavy dark grey steel front door with keypad", "width": 0.9, "height": 2.05,
        "edge": "left", "opens": "away from the camera", "way": None, "gap": False, "only": True, "movedBy": "", "state": "open",
        "rooms": ["studio", "hall"]}


def test_the_shot_text_keeps_the_action_and_hands_its_sound_to_the_sound_line():
    shot, sound = cp.split_shot(ENGLISH)
    assert shot == "Narin stands on the left. Baek Eunho nods once."
    assert sound == "follow her question with a rustle of clothing"
    assert cp.split_shot("Audio cues for the separate mix: birds and wind. She smiles.") == ("She smiles.", "birds and wind")
    assert cp.split_shot(None) == ("", "")


def test_each_person_in_frame_is_told_by_two_or_three_features_their_clothes_and_side():
    narin, eunho, bora = cp.people_from(STAGING, LOOK, {"x": {"name": "Baek Eunho", "behind": "yes"}})
    assert narin == cp.Person("Narin", "screen left", ("female, about 20 years old", "natural dark brown hair, half-up with bangs",
                                                       "slightly petite"), "an ivory cardigan and jeans", None, True)
    assert eunho.features == ("male, about 21 years old", "silvery grey hair", "tall") and eunho.wearing == "a long black trench coat"
    assert eunho.hidden == "behind" and not eunho.mouth_seen
    assert bora == cp.Person("Bora", "screen centre", (), "white sneakers", None, True)
    mid, = cp.people_from("In frame: Narin in the center, in the middle ground, lying.", LOOK, None)
    assert mid.side == "centre of the frame" and mid.wearing == "an ivory cardigan and jeans"
    face, = cp.people_from("In frame: Bo at screen right, x.", "Bo: age 9", {"k": {"name": "Bo", "mouth": "yes"}})
    assert face.hidden == "face" and face.mouth_seen and face.features == ("9",)
    gone, = cp.people_from("In frame: Bo at screen right, x.", "Bo: hairstyle bob", {"k": {"name": "Bo"}})
    assert gone.hidden == "all" and not gone.mouth_seen and gone.features == ("bob",)
    assert cp.people_from("Nobody here.", LOOK, None) == ()


def test_a_door_is_told_by_its_look_size_hinges_and_swing_and_moves_once_by_a_seen_hand():
    """3-3/3-4: a door named only was drawn wooden and four times too wide; 3-5: a door with no hand on it swung to and fro."""
    still = cp.door_sentence(DOOR)
    assert still == ("The Studio Front Door is a single heavy dark grey steel front door with keypad, about 0.9 m wide and "
                     "2.05 m tall (as wide as 2 adults standing shoulder to shoulder, a little taller than a tall adult), hinged "
                     "on its left edge as seen here, opening away from the camera. It is the only door here.")
    moving = cp.door_sentence({**DOOR, "way": "closes", "gap": True, "only": False,
                               "movedBy": "pulling it from the studio, and by pushing it from the hall"})
    assert "It is the only door" not in moving
    assert moving.endswith("It closes only while a hand seen in the picture moves it by its handle (it is closed by pulling it "
                           "from the studio, and by pushing it from the hall), in one smooth, steady swing in one direction, "
                           "and then it rests. A narrow gap stays open to the end.")
    opening = cp.door_sentence({**DOOR, "way": "opens", "movedBy": "x"})
    assert "It opens only while a hand" in opening and "(it is closed by" not in opening
    assert cp.door_sentence({**DOOR, "name": "the Gate", "width": None, "edge": None}) == (
        "the Gate is a single heavy dark grey steel front door with keypad. It is the only door here.")


def test_a_door_size_is_said_in_metres_and_against_people():
    assert cp._door_size(0.45, 1.8) == "about 0.5 m wide and 1.80 m tall (as wide as one adult's shoulders, about as tall as an adult)"
    assert cp._door_size(1.8, 2.6) == ("about 1.8 m wide and 2.60 m tall (as wide as 4 adults standing shoulder to shoulder, much "
                                       "taller than an adult)")
    assert cp._door_size(0.9, None) == "about 0.9 m wide (as wide as 2 adults standing shoulder to shoulder)"
    assert cp._door_size(None, 2.0) == ""


def test_the_place_is_the_cameras_room_and_the_room_through_a_door_left_open():
    record = {"rooms": [{"roomId": "studio", "label": "Studio", "finishes": "Cream walls.", "light": "Morning sun."},
                        {"roomId": "hall", "label": "Hall"}]}
    assert cp.place_words(record, {"room": "studio"}, [DOOR]) == ("Studio (Cream walls); light: Morning sun", "Hall")
    assert cp.place_words(record, {"room": "studio"}, [{**DOOR, "state": "closed"}]) == ("Studio (Cream walls); light: Morning sun", "")
    assert cp.place_words(record, {"room": "nowhere"}, []) == ("", "")
    assert cp.place_words(None, {"room": "studio"}) == ("", "")


def test_every_speaker_says_their_line_in_its_language_while_every_seen_listener_keeps_lips_closed():
    """1-1, 2026-12-20: told to smile back as he spoke, the listener laughed open-mouthed over the boy's line."""
    people = cp.people_from(STAGING, LOOK, {"x": {"name": "Baek Eunho", "behind": "yes"}})
    text = cp.compose(cp.Parts(shot="She asks.", people=people, place="Studio", beyond="Hall", doors=(DOOR,),
                               lines=(cp.Line("Narin", "잠깐. 뭐라고?"), cp.Line("Bora", "Wait."), cp.Line("Baek Eunho", "응.")),
                               sound="a rustle", end_frame=True))
    assert text.startswith("Start exactly from the first frame and end exactly on the last frame. " + cp.KEEP + "\nShe asks.\n")
    assert '- Narin says in Korean: "잠깐. 뭐라고?" While Narin speaks, Bora listens with lips closed.' in text
    assert '- Bora says in English: "Wait." While Bora speaks, Narin listens with lips closed.' in text
    assert '- Baek Eunho says in Korean: "응." While Baek Eunho speaks, Narin and Bora listen with lips closed.' in text
    assert "Place: Studio. Beyond the door: Hall. The walls" in text and cp.door_sentence(DOOR) in text
    assert "Seen only from behind for the whole clip: the back of Baek Eunho's head" in text
    assert text.endswith(f"Sound: a rustle. No music. No speech other than the lines above.\n{cp.SLOW} {cp.ONE_SHOT} {cp.NO_TEXT}")
    assert cp.words(text) < 300


def test_a_clip_whose_lines_are_laid_afterwards_or_has_none_keeps_every_mouth_closed():
    laid = cp.compose(cp.Parts(shot="He nods.", lines=(cp.Line("Narin", "응."),), silent=True, first_frame=False))
    assert "says" not in laid and "Nobody speaks in this clip: every mouth stays gently closed." in laid
    assert "Sound: natural sound effects and ambience of the scene. No music. No speech." in laid
    assert not laid.startswith("Start exactly")
    hidden = cp.compose(cp.Parts(shot="x", people=(cp.Person("Bo", hidden="face"), cp.Person("Al", hidden="all"))))
    assert "- Bo. Bo's eyes and nose stay hidden for the whole clip" in hidden and "- Al. Al's face stays hidden" in hidden
    one = cp.compose(cp.Parts(shot="x", people=(cp.Person("Bo"),), lines=(cp.Line("Bo", "Hi."),)))
    assert '- Bo says in English: "Hi."\n' in one


def test_the_short_text_of_a_real_clip_stays_far_under_the_documented_limit():
    people = cp.people_from(STAGING, LOOK, None)
    text = cp.compose(cp.Parts(shot=cp.split_shot(ENGLISH * 6)[0], people=people, doors=(DOOR,), place="Studio",
                               lines=(cp.Line("Narin", "잠깐."),)))
    assert cp.words(text) < 1000

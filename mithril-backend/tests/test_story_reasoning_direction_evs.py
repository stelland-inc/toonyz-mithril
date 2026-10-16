"""Tests for Pass B (direction) merging EVS scene-tier fields (#686/#690)."""

from app.core.story_reasoning import _apply_direction


def _scene(**over) -> dict:
    base = {"clips": [{"clipIndex": 0}]}
    base.update(over)
    return base


def _direction_item(**over) -> dict:
    base = {
        "scene_index": 0,
        "direction_archetype": "pursuit",
        "direction_style_mood": "handheld urgency",
        "cinematic_approach": "wide tracking shot",
        "clips": [],
    }
    base.update(over)
    return base


def test_valid_evs_fields_merge_onto_scene() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(
        movement="tracking",
        shot_transition="smash_cut",
        sound_cue="distant thunder rumble",
        rhythm="fast_paced",
        directing_intent="인간은 매우 작아 보인다. 용은 거의 움직이지 않는다.",
        emotion="긴장 → 압박 → 경외",
    )])
    assert scenes[0]["movement"] == "tracking"
    assert scenes[0]["shotTransition"] == "smash_cut"
    assert scenes[0]["soundCue"] == "distant thunder rumble"
    assert scenes[0]["rhythm"] == "fast_paced"
    assert scenes[0]["directingIntent"] == "인간은 매우 작아 보인다. 용은 거의 움직이지 않는다."
    assert scenes[0]["emotion"] == "긴장 → 압박 → 경외"


def test_omitted_evs_fields_leave_scene_without_them() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item()])
    assert "movement" not in scenes[0]
    assert "shotTransition" not in scenes[0]
    assert "soundCue" not in scenes[0]
    assert "rhythm" not in scenes[0]
    assert "directingIntent" not in scenes[0]
    assert "emotion" not in scenes[0]


def test_blank_directing_intent_and_emotion_are_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(directing_intent="  ", emotion="")])
    assert "directingIntent" not in scenes[0]
    assert "emotion" not in scenes[0]


def test_invalid_enum_values_are_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(movement="warp_speed", shot_transition="teleport", rhythm="chaotic")])
    assert "movement" not in scenes[0]
    assert "shotTransition" not in scenes[0]
    assert "rhythm" not in scenes[0]


def test_blank_sound_cue_is_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(sound_cue="   ")])
    assert "soundCue" not in scenes[0]


# --- emotion arrow normalization (#691 follow-up) -------------------------------------

def test_emotion_normalizes_observed_quote_arrow_substitutes() -> None:
    """Real strings from a gemini-2.5-pro run that emitted '">"' instead of U+2192."""
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion='Mystery ">" Vulnerability ">" Dread')])
    assert scenes[0]["emotion"] == "Mystery → Vulnerability → Dread"


def test_emotion_normalizes_bare_double_quote_where_arrow_was_dropped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion='Awe "" Tension ">" Subtle Shock')])
    assert scenes[0]["emotion"] == "Awe → Tension → Subtle Shock"


def test_emotion_normalizes_ascii_arrows_and_bare_gt() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion="calm -> unease => dread > panic")])
    assert scenes[0]["emotion"] == "calm → unease → dread → panic"


def test_emotion_already_canonical_is_preserved() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion="Foreboding → Gravity → Calm Acceptance")])
    assert scenes[0]["emotion"] == "Foreboding → Gravity → Calm Acceptance"


def test_emotion_without_separator_survives_unchanged() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion="steady dread throughout")])
    assert scenes[0]["emotion"] == "steady dread throughout"


def test_emotion_real_quoted_speech_is_not_split() -> None:
    """A quote pair enclosing actual text must not read as a separator."""
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion='he says "stop" -> fear')])
    assert scenes[0]["emotion"] == 'he says "stop" → fear'


def test_emotion_collapses_doubled_and_trailing_separators() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion="awe ->-> dread ->")])
    assert scenes[0]["emotion"] == "awe → dread"


def test_emotion_of_only_separators_is_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(emotion=" -> -> ")])
    assert "emotion" not in scenes[0]


# --- malformed emotion flows (#940 follow-up) ------------------------------------------

# Verbatim from a real part doc: the model narrated its output format after the first step.
LEAKED_EMOTION = 'resolve → " and → is the only thing outputted. No further text or explanation. ```'


def test_emotion_with_leaked_instruction_text_is_dropped() -> None:
    scenes = [_scene(emotion="stale")]
    _apply_direction(scenes, [_direction_item(emotion=LEAKED_EMOTION)])
    assert scenes[0]["emotion"] == "stale"  # not overwritten with the chatter


def test_emotion_with_sentence_long_step_is_dropped() -> None:
    scenes = [_scene()]
    long_step = "calm → " + "she keeps explaining what she will write next in great detail"
    _apply_direction(scenes, [_direction_item(emotion=long_step)])
    assert "emotion" not in scenes[0]


def test_emotion_real_korean_flows_survive() -> None:
    scenes = [_scene(), _scene()]
    _apply_direction(scenes, [
        _direction_item(scene_index=0, emotion="미안함 → 당황 → 묘한 긴장감 → 결심"),
        _direction_item(scene_index=1, emotion="기대감 → 불안 → 경계"),
    ])
    assert scenes[0]["emotion"] == "미안함 → 당황 → 묘한 긴장감 → 결심"
    assert scenes[1]["emotion"] == "기대감 → 불안 → 경계"

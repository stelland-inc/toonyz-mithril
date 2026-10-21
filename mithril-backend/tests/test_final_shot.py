"""#969: the final shot is read from the text that reaches the models, never the placeholder."""

from app.core.final_shot import resolve_final_shot

BEAT_DOC = {
    "beats": [{"text": "She turns"}],
    "cameraTechnique": "push_in",
    "cameraMove": "",
    "dynamicDescriptionA": "ECU (12°) fixed on her eye",
}
BEAT_PROMPT = "one continuous shot. Camera: slow push-in. Avoid: cuts, camera shake, flickering light"


def test_beat_clip_framing_comes_from_start_frame():
    r = resolve_final_shot(BEAT_DOC, BEAT_PROMPT, "Close-up of her face at a window", None)
    assert r["openingShot"] == "close_up"
    assert r["closingShot"] is None
    assert r["framingSource"] == "start_frame"
    assert r["primaryMove"] == "dolly"
    assert r["moveSource"] == "camera_line"


def test_beat_clip_closing_shot_from_end_frame():
    r = resolve_final_shot(BEAT_DOC, BEAT_PROMPT, "Close-up of her face", "Wide shot of the room")
    assert r["openingShot"] == "close_up"
    assert r["closingShot"] == "wide"


def test_beat_clip_end_frame_same_framing_is_not_a_closing_shot():
    r = resolve_final_shot(BEAT_DOC, BEAT_PROMPT, "Close-up of her", "Close-up of her, eyes shut")
    assert r["closingShot"] is None


def test_beat_clip_ignores_archive_description():
    r = resolve_final_shot(BEAT_DOC, BEAT_PROMPT, "She stands at a window", None)
    assert r["openingShot"] is None
    assert r["framingSource"] is None


def test_beat_clip_move_falls_back_to_camera_line():
    doc = {**BEAT_DOC, "cameraTechnique": "", "cameraMove": "slow pan across the room"}
    assert resolve_final_shot(doc, BEAT_PROMPT, None, None)["primaryMove"] == "pan"


def test_dutch_angle_technique_defers_to_camera_line():
    doc = {**BEAT_DOC, "cameraTechnique": "dutch_angle", "cameraMove": "slow push-in"}
    assert resolve_final_shot(doc, BEAT_PROMPT, None, None)["primaryMove"] == "dolly"


def test_multi_shot_reads_each_shots_camera():
    prompt = "Shot 1: she runs, camera MS (40°) tracking. Shot 2: she stops, camera ECU (12°) fixed."
    r = resolve_final_shot({"beats": []}, prompt, None, None)
    assert r["openingShot"] == "medium"
    assert r["closingShot"] == "extreme_close_up"
    assert r["primaryMove"] == "tracking"
    assert r["framingSource"] == "video_prompt"


def test_legacy_clip_parses_video_prompt():
    prompt = "Dynamic Description: ECU (14°) fixed, then a slow pull-out to a CU (28°). Avoid: handheld"
    r = resolve_final_shot({"beats": []}, prompt, "Wide shot", None)
    assert r["openingShot"] == "extreme_close_up"
    assert r["closingShot"] == "close_up"
    assert r["primaryMove"] == "dolly"
    assert r["framingSource"] == "video_prompt"


def test_avoid_list_is_not_read_as_a_move():
    r = resolve_final_shot({"beats": []}, "Dynamic Description: ECU (14°) fixed. Avoid: handheld, shaky", None, None)
    assert r["primaryMove"] == "static"


def test_silent_text_gives_all_none_full_object():
    r = resolve_final_shot({"beats": []}, "A woman waits.", None, None)
    assert r == {
        "openingShot": None,
        "closingShot": None,
        "primaryMove": None,
        "framingSource": None,
        "moveSource": None,
    }


def test_angle_beats_token():
    r = resolve_final_shot({"beats": []}, "CU (15°) on her hand", None, None)
    assert r["openingShot"] == "extreme_close_up"


def test_attach_final_shot_writes_full_object_with_none_gaps():
    from app.core.final_shot import attach_final_shot

    built = {"doc": {"beats": []}, "video_prompt_a": "A woman waits."}
    attach_final_shot(built, {"imagePrompt": "unused for a legacy clip"})
    assert built["doc"]["finalShot"] == {
        "openingShot": None,
        "closingShot": None,
        "primaryMove": None,
        "framingSource": None,
        "moveSource": None,
    }


def test_attach_final_shot_uses_the_storyboard_clip_start_frame():
    from app.core.final_shot import attach_final_shot

    built = {"doc": dict(BEAT_DOC), "video_prompt_a": BEAT_PROMPT}
    attach_final_shot(built, {"imagePrompt": "Wide shot of an alley"})
    assert built["doc"]["finalShot"]["openingShot"] == "wide"


def test_attach_final_shot_tolerates_a_missing_storyboard_clip():
    from app.core.final_shot import attach_final_shot

    built = {"doc": dict(BEAT_DOC), "video_prompt_a": BEAT_PROMPT}
    attach_final_shot(built, None)
    assert built["doc"]["finalShot"]["openingShot"] is None


def test_gate_defaults_off():
    from app.config import Settings

    assert Settings.model_fields["direction_final_shot_enabled"].default is False

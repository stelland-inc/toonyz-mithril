"""#970: `place_id` from the model becomes `placeId`, and the handler stamps `placeSource`."""

import logging

from app.config import Settings
from app.workers.handlers import story_adaptation_generation as handler
from app.workers.handlers.story_adaptation_generation import _stamp_place_sources, _to_camel_case_result

CONTEXT = {
    "carriedPlaceId": "L_SUWAN_YARD",
    "carriedFromPart": 0,
    "partPlaceIds": ["L_TAESEOB_HOUSE", "L_SUWAN_KITCHEN"],
    "placeNames": {"L_SUWAN_YARD": "수완의 집 마당"},
}


def _raw(*place_ids):
    scenes = []
    for place in place_ids:
        scene = {"scene_title": "a", "hook_type": "escalation", "clips": []}
        if place is not ...:
            scene["place_id"] = place
        scenes.append(scene)
    return {"adapted_scenes": scenes}


def test_place_id_is_mapped_when_the_model_sent_it():
    scenes = _to_camel_case_result(_raw("L_SUWAN_YARD", " L_TAESEOB_HOUSE ", "", None))["adaptedScenes"]
    assert [s["placeId"] for s in scenes] == ["L_SUWAN_YARD", "L_TAESEOB_HOUSE", None, None]


def test_no_place_keys_when_the_model_sent_none():
    (scene,) = _to_camel_case_result(_raw(...))["adaptedScenes"]
    assert "placeId" not in scene and "placeSource" not in scene


def _scene(place_id=...):
    return {} if place_id is ... else {"placeId": place_id}


def test_each_place_source_value():
    scenes = [
        _scene("L_TAESEOB_HOUSE"),  # named in this part
        _scene("L_SUWAN_YARD"),  # carried from the previous part
        _scene("L_GALLERY"),  # not in the source
        _scene("C_SUWAN"),  # not a location
        _scene(None),
        _scene(),  # the model left it out
    ]
    _stamp_place_sources("j", scenes, CONTEXT)
    assert [s["placeSource"] for s in scenes] == ["text", "carried", "outside", "outside", "none", "none"]
    assert [s["placeId"] for s in scenes] == ["L_TAESEOB_HOUSE", "L_SUWAN_YARD", "L_GALLERY", "C_SUWAN", None, None]


def test_an_unsupported_id_is_kept_as_written_and_not_rewritten():
    scene = {"placeId": "L_GALLERY", "clips": [{"backgroundContext": "조용한 갤러리"}]}
    _stamp_place_sources("j", [scene], CONTEXT)
    assert scene["placeId"] == "L_GALLERY"
    assert scene["clips"][0]["backgroundContext"] == "조용한 갤러리"


def test_first_part_has_no_carried_place():
    context = {**CONTEXT, "carriedPlaceId": None, "carriedFromPart": None}
    scenes = [_scene("L_SUWAN_YARD")]
    _stamp_place_sources("j", scenes, context)
    assert scenes[0]["placeSource"] == "outside"


def test_no_context_leaves_the_scenes_untouched():
    scenes = [_scene("L_SUWAN_YARD"), _scene()]
    _stamp_place_sources("j", scenes, None)
    assert scenes == [{"placeId": "L_SUWAN_YARD"}, {}]


def test_malformed_scenes_are_skipped():
    scenes = ["bad", _scene("L_SUWAN_YARD")]
    _stamp_place_sources("j", scenes, CONTEXT)
    assert scenes[1]["placeSource"] == "carried"


def test_logs_counts_only(caplog):
    scenes = [_scene("L_TAESEOB_HOUSE"), _scene("L_GALLERY")]
    with caplog.at_level(logging.INFO, logger=handler.logger.name):
        _stamp_place_sources("j", scenes, CONTEXT)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "place sources" in logged
    for private in ("L_TAESEOB_HOUSE", "L_GALLERY", "L_SUWAN_YARD"):
        assert private not in logged


def test_gate_defaults_off():
    assert Settings.model_fields["story_adaptation_place_continuity_enabled"].default is False

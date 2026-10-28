import json
from pathlib import Path

from app.prompts.story_adaptation import STORY_ADAPTATION_SCHEMA, _build_prompt
from app.core.shot_camera import _SCENE_PURPOSE_TO_ARCHETYPE
from app.core.story_reasoning import _SCENE_PURPOSE_TO_GOAL
from app.services.datasets import scene_tags
from app.workers.handlers.story_adaptation_generation import _derive_scene_tier

_SPEC = json.loads(Path(scene_tags._SPEC_PATH).read_text(encoding="utf-8"))
_NEW = {"discovery", "comedic_payoff", "emotional_turn"}


def _scene_props() -> dict:
    return STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]["items"]["properties"]


def test_schema_scene_purpose_enum_equals_spec():
    assert _scene_props()["scene_purpose"]["enum"] == [e["tag"] for e in _SPEC["scene_purpose"]]


def test_schema_hook_type_enum_equals_spec():
    assert _scene_props()["hook_type"]["enum"] == [e["tag"] for e in _SPEC["scene_tag"]]


def test_scene_purpose_drops_merged_pair_and_has_twelve():
    enum = _scene_props()["scene_purpose"]["enum"]
    assert len(enum) == 12
    assert "reveal" not in enum and "cliffhanger" not in enum
    assert _NEW <= set(enum)


def test_discovery_is_core_and_legacy_reveal_stays_core():
    assert _derive_scene_tier(None, "discovery", None) == "core"
    assert _derive_scene_tier(None, "reveal", None) == "core"
    assert _derive_scene_tier(None, "comedic_payoff", None) == "standard"


def test_fallback_maps_cover_new_and_legacy_purposes():
    for tag in _NEW | {"reveal", "cliffhanger"}:
        assert tag in _SCENE_PURPOSE_TO_GOAL
        assert tag in _SCENE_PURPOSE_TO_ARCHETYPE
    assert _SCENE_PURPOSE_TO_GOAL["discovery"] == "shock"
    assert _SCENE_PURPOSE_TO_GOAL["emotional_turn"] == "emotion"


def test_every_spec_purpose_has_fallbacks():
    for e in _SPEC["scene_purpose"]:
        assert e["tag"] in _SCENE_PURPOSE_TO_GOAL
        assert e["tag"] in _SCENE_PURPOSE_TO_ARCHETYPE


def test_prompt_renders_spec_definitions():
    _assert_renders(_build_prompt("본문", "", "30", "", adaptation_mode="trailer"))
    # Stage 4 v24: the animation prompt lists hookType values bare, without glosses.
    animation = _build_prompt("본문", "", "30", "", adaptation_mode="animation")
    for e in _SPEC["scene_purpose"]:
        assert f"{e['tag']}({e['name_ko']}: {e['definition']})" in animation
    for e in _SPEC["scene_tag"]:
        assert e["tag"] in animation


def _assert_renders(prompt: str) -> None:
    for e in _SPEC["scene_purpose"] + _SPEC["scene_tag"]:
        assert f"{e['tag']}({e['name_ko']}: {e['definition']})" in prompt
    assert "romance_tension으로 태깅" in prompt

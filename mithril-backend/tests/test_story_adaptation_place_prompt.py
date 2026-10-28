"""#970: the place-continuity section of the Story Adaptation prompt and its schema property.

Gate OFF must render byte-identical to v19 apart from the v22 clip-budget wording (2~8 clips per scene
now defers to the clip budget). The hashes below are the sha256 of that rendering of `SOURCE`; if the prompt changes on purpose later, regenerate them in the
same commit as the version bump.
"""

import hashlib
import json

import pytest

from app.prompts.story_adaptation import (
    ACTIVE_STORY_ADAPTATION_PROMPT,
    STORY_ADAPTATION_SCHEMA,
    _build_place_section,
    _build_prompt,
    build_story_adaptation_schema,
)

SOURCE = "수완은 L_SUWAN_YARD에서 C_SUWAN과 이야기했다. “내가 그린 거거든.”"

V19 = {
    ("animation", False): "dc4789a927d47391bf7680d6fbe8daa926baef6280a3a52da5d2a32affa8758d",
    ("animation", True): "bedff41936d4c376db77f3f365ae7b817ff5098ecbdb5af46c651238b3cd3321",
    ("trailer", False): "4c894889b1918245174a77617d4e822a178b76920128f4713fb46764fde4cb2b",
    ("trailer", True): "4c0ea8cbe7b8e1da52948b34b50e4d9fcd7bcf67e1f356d6e2a0dd42577a175b",
}
SCHEMA_V19 = {
    False: "3bb99bcc60a2f6eaee0fe5673bec314c99a5f72f19144404546db62a32526eaf",
    True: "cca8167d35d81f9c89857c1f063218524e8c6c6191dda18924c14eaa5d1b5fb7",
}


def _render(mode: str, extras: bool, **place) -> str:
    flags = {"open_question_fields_enabled": True, "multi_shot_enabled": True} if extras else {}
    return _build_prompt(SOURCE, "romance", "5분", "", adaptation_mode=mode, **flags, **place)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(("mode", "extras"), list(V19))
def test_gate_off_renders_byte_identical_to_v19(mode, extras):
    assert _sha(_render(mode, extras)) == V19[(mode, extras)]
    # A carried place alone does nothing while the gate is off.
    off = _render(mode, extras, place_continuity_enabled=False, carried_place_id="L_SUWAN_YARD",
                  carried_place_name="수완의 집 마당")
    assert _sha(off) == V19[(mode, extras)]


@pytest.mark.parametrize("oq", [False, True])
def test_gate_off_schema_is_the_same_object_and_content(oq):
    schema = build_story_adaptation_schema(oq, False)
    assert _sha(json.dumps(schema, sort_keys=True)) == SCHEMA_V19[oq]
    if not oq:
        assert schema is STORY_ADAPTATION_SCHEMA


def _scene_props(schema: dict) -> dict:
    return schema["properties"]["adapted_scenes"]["items"]["properties"]


def test_gate_on_schema_adds_only_an_optional_place_id():
    schema = build_story_adaptation_schema(False, True)
    added = set(_scene_props(schema)) - set(_scene_props(STORY_ADAPTATION_SCHEMA))
    assert added == {"place_id"}
    assert _scene_props(schema)["place_id"] == {"type": "STRING"}
    assert "place_id" not in schema["properties"]["adapted_scenes"]["items"]["required"]
    assert "place_id" not in _scene_props(STORY_ADAPTATION_SCHEMA)  # the shared schema is not written to


def test_both_flags_add_both_property_sets():
    added = set(_scene_props(build_story_adaptation_schema(True, True))) - set(_scene_props(STORY_ADAPTATION_SCHEMA))
    assert added == {"open_question_count", "spoiler_score", "place_id"}


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_gate_on_with_a_carried_place(mode):
    prompt = _render(mode, False, place_continuity_enabled=True, carried_place_id="L_SUWAN_YARD",
                     carried_place_name="수완의 집 마당")
    assert "직전 파트의 마지막 장소는 L_SUWAN_YARD (수완의 집 마당)입니다" in prompt
    assert "place_id" in prompt
    assert "지어내지 마세요" in prompt
    # After the source text, before the closing instruction.
    assert prompt.index(SOURCE) < prompt.index("장소 규칙:") < prompt.index("위 원칙에 따라 JSON으로 출력하세요.")


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_gate_on_without_a_carried_place_keeps_the_rest(mode):
    prompt = _render(mode, False, place_continuity_enabled=True)
    assert "장소 규칙:" in prompt
    assert "직전 파트" not in prompt
    assert "place_id" in prompt
    assert "지어내지 마세요" in prompt


def test_carried_place_without_a_name_uses_the_id_alone():
    section = _build_place_section(True, "L_HOME", None)
    assert "L_HOME입니다" in section
    assert "(" not in section.split("L_HOME")[1].split("입니다")[0]


def test_section_is_empty_when_off():
    assert _build_place_section(False, "L_HOME", "집") == ""


def test_the_place_section_is_in_the_content_hash():
    extras = "\n".join(ACTIVE_STORY_ADAPTATION_PROMPT._hash_extra)
    assert "장소는 " in extras  # _PLACE_CARRIED_LINE
    assert "지어내지 마세요" in extras  # _PLACE_CONTINUITY_INSTRUCTION
    assert "def _build_place_section" in extras
    assert "place_id" in extras
    assert ACTIVE_STORY_ADAPTATION_PROMPT.version == "v22"

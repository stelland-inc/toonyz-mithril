"""#968 child 2: glossary source-facts gate, schema, selection and post-processing."""

import asyncio

import pytest

from app.config import Settings
from app.prompts.id_converter import (
    ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT,
    GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,
    GLOSSARY_SYSTEM_PROMPT,
)
from app.workers.handlers import id_converter_generation as handler

_AGE_ENUM = ["young_child", "pre_teen", "teenager", "young_adult", "middle_aged", "elderly"]

# The gate-OFF request schema, frozen: glossary v2 (#1015) added the entity-level `itemKind`.
_V1_SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "type": {"type": "string", "enum": ["CHARACTER", "ITEM", "LOCATION"]},
                    "role": {"type": "string", "enum": ["main", "supporting", "extra"]},
                    "itemKind": {"type": "string", "enum": ["object", "clothing", "food_or_drink", "background"]},
                    "variants": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "description": {"type": "string"},
                                "tags": {"type": "array", "items": {"type": "string"}},
                                "ageCategory": {
                                    "type": "string",
                                    "enum": _AGE_ENUM,
                                    "description": "Life stage of the character at this variant. Omit for ITEM/LOCATION or genuinely unknown character age.",
                                },
                            },
                            "required": ["id", "description"],
                        },
                    },
                },
                "required": ["name", "type", "role", "variants"],
            },
        }
    },
    "required": ["entities"],
}


def test_gate_defaults_off():
    assert Settings.model_fields["id_converter_glossary_source_facts_enabled"].default is False


def test_gate_off_schema_is_todays_schema():
    assert handler._glossary_response_schema(False) == _V1_SCHEMA


def test_gate_on_schema_adds_only_the_two_fields():
    schema = handler._glossary_response_schema(True)
    props = schema["properties"]["entities"]["items"]["properties"]["variants"]["items"]["properties"]
    assert props["gender"] == {"type": "string", "enum": ["female", "male", "unknown"]}
    assert "genderEvidence" in props
    props.pop("gender")
    props.pop("genderEvidence")
    assert schema == _V1_SCHEMA
    # required list untouched: the model may omit them; post-processing defaults gender.
    assert handler._glossary_response_schema(True)["properties"]["entities"]["items"]["properties"][
        "variants"]["items"]["required"] == ["id", "description"]


def test_template_selection_and_v1_untouched():
    assert handler._glossary_template(False) is ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT
    assert handler._glossary_template(True) is ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT
    assert ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT.version == "v2"
    assert ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT.id == "id_converter_glossary_source_facts"
    assert ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT.version == "v3"
    assert ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT.render(text="x", file_uri=None) == GLOSSARY_SYSTEM_PROMPT + "\nTEXT CONTENT:\nx"


def test_source_facts_prompt_carries_the_four_changes():
    p = GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT
    assert "## Gender (CHARACTER variants only)" in p
    assert "genderEvidence" in p and "그녀 outranks 그" in p
    assert "Do not put emotions, poses, scene states" in p
    assert "Never use _YOUNG for the present-day variant." in p
    assert "is not a cue" in p  # first person / job title are not gender cues
    assert "깁스" in p and "초췌" in p
    assert "_ADULT or _PRESENT" not in p
    assert "후회로 가득 찬 모습" not in p  # old scene-state example is gone


class _FakeProvider:
    def __init__(self, entities):
        self.entities = entities
        self.calls = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append({"prompt": prompt, "schema": schema, **kwargs})
        return {"entities": self.entities}, {}


def _run(source_facts, entities, monkeypatch):
    provider = _FakeProvider(entities)
    monkeypatch.setattr(handler, "get_llm_provider", lambda _name: provider)
    out, _usage = asyncio.run(handler._analyze_glossary_with_gemini("본문", None, "key", source_facts=source_facts))
    return out, provider.calls[0]


def test_off_request_equals_v1_request(monkeypatch):
    _out, call = _run(False, [], monkeypatch)
    assert call["prompt"] == ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT.render(text="본문", file_uri=None)
    assert call["schema"] == _V1_SCHEMA
    assert call["meta"]["prompt_version"] == "v2"


def test_on_request_uses_new_template(monkeypatch):
    _out, call = _run(True, [], monkeypatch)
    assert call["prompt"] == ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT.render(text="본문", file_uri=None)
    assert call["schema"] != _V1_SCHEMA


def _entities():
    return [
        {"name": "엘리사", "type": "CHARACTER", "role": "main", "variants": [
            {"id": "C_ELISA_PRESENT", "description": "d", "ageCategory": "young_adult",
             "gender": "female", "genderEvidence": "그녀는\x00 " + "가" * 60},
            {"id": "C_ELISA_CHILD", "description": "d", "gender": "bogus", "genderEvidence": "x"},
            {"id": "C_ELISA_TEEN", "description": "d"},
            {"id": "C_ELISA_ELDER", "description": "d", "gender": "unknown", "genderEvidence": "그녀"},
        ]},
        {"name": "검", "type": "ITEM", "role": "main", "variants": [
            {"id": "I_SWORD", "description": "d", "ageCategory": "elderly", "gender": "male", "genderEvidence": "그는"},
        ]},
    ]


def test_on_postprocessing(monkeypatch):
    out, _call = _run(True, _entities(), monkeypatch)
    present, child, teen, elder = out[0]["variants"]
    assert present["gender"] == "female"
    assert len(present["genderEvidence"]) == 40 and "\x00" not in present["genderEvidence"]
    assert (child["gender"], child["genderEvidence"]) == ("unknown", "")  # invalid value
    assert (teen["gender"], teen["genderEvidence"]) == ("unknown", "")  # omitted by the model
    assert (elder["gender"], elder["genderEvidence"]) == ("unknown", "")  # quote dropped when unknown
    item = out[1]
    assert "role" not in item
    assert set(item["variants"][0]) == {"id", "description"}  # ageCategory, gender, evidence all dropped


def test_on_postprocessing_drops_a_gender_whose_quote_is_not_a_cue(monkeypatch):
    """First sandbox project: 나는 and 김 검사님 came back as female/male evidence."""
    entities = [{"name": "한여름", "type": "CHARACTER", "role": "main", "variants": [
        {"id": "C_A", "description": "d", "gender": "female", "genderEvidence": "나는"},
        {"id": "C_B", "description": "d", "gender": "male", "genderEvidence": "김 검사님"},
        {"id": "C_C", "description": "d", "gender": "male", "genderEvidence": "그는"},
        {"id": "C_D", "description": "d", "gender": "male", "genderEvidence": ""},
        {"id": "C_E", "description": "d", "gender": "female", "genderEvidence": "그는"},  # wrong-gender cue
    ]}]
    out, _call = _run(True, entities, monkeypatch)
    got = [(v["gender"], v["genderEvidence"]) for v in out[0]["variants"]]
    assert got == [("unknown", ""), ("unknown", ""), ("male", "그는"), ("unknown", ""), ("unknown", "")]


def test_off_postprocessing_leaves_gender_fields_alone(monkeypatch):
    out, _call = _run(False, _entities(), monkeypatch)
    assert out[0]["variants"][1]["gender"] == "bogus"  # untouched
    assert "ageCategory" not in out[1]["variants"][0]
    assert "role" not in out[1]


def test_item_rules_reach_every_glossary_template():
    """#1015: the item rules live in the shared base prompt, so all three templates carry them."""
    from app.prompts.id_converter import GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT

    for p in (GLOSSARY_SYSTEM_PROMPT, GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT, GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT):
        assert p.count("## Item rules (ITEM entities)") == 1
        assert "is NEVER an ITEM" in p and "two or more separate scenes" in p
        assert "set `itemKind`" in p
        assert "Recurrent/Symbolic Items" not in p


def _item(name, kind=None):
    entity = {"name": name, "type": "ITEM", "role": "extra", "variants": [{"id": "I_X", "description": "d"}]}
    if kind is not None:
        entity["itemKind"] = kind
    return entity


@pytest.mark.parametrize("source_facts", [False, True])
def test_non_object_items_are_dropped(monkeypatch, source_facts):
    """#1015: clothing, food and background ITEMs never reach the glossary; `itemKind` is not saved."""
    entities = [
        {"name": "수아", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_SUA_PRESENT", "description": "d"}]},
        _item("수아의 휴대폰", "object"),
        _item("수아의 원피스", "clothing"),
        _item("쌀국수", "food_or_drink"),
        _item("플라밍고 튜브", "background"),
        _item("수아의 약"),  # omitted: kept
        _item("열쇠", "weapon"),  # unknown value: kept
        {"name": "리조트", "type": "LOCATION", "itemKind": "background", "variants": []},  # not an ITEM: kept
    ]
    out, _call = _run(source_facts, entities, monkeypatch)
    assert [e["name"] for e in out] == ["수아", "수아의 휴대폰", "수아의 약", "열쇠", "리조트"]
    assert all("itemKind" not in e for e in out)


def test_postprocess_returns_dropped_items():
    entities = [_item("수아의 휴대폰", "object"), _item("수아의 샌들", "clothing")]
    assert handler._postprocess_glossary_entities(entities, False) == ["수아의 샌들=clothing"]
    assert [e["name"] for e in entities] == ["수아의 휴대폰"]


class _Service:
    def __init__(self, data=None, error=None):
        self.data, self.error = data, error

    async def get_data(self, _project_id):
        if self.error:
            raise self.error
        return self.data


@pytest.mark.parametrize(
    "data, error, first",
    [
        (None, None, True),  # no doc
        ({}, None, True),
        ({"glossary": []}, None, True),  # upload wrote an empty glossary first
        ({"glossary": [{"name": "a"}]}, None, False),
        ({"glossary": [{"name": "a"}], "glossaryVersion": None}, None, False),  # pre-#771
        (None, RuntimeError("boom"), False),  # unreadable: safe prompt
    ],
)
def test_first_conversion_check(data, error, first):
    assert asyncio.run(handler._is_first_conversion(_Service(data, error), "p1")) is first


def test_gate_on_with_existing_glossary_keeps_v1(monkeypatch):
    """NFR4: the job computes gate AND first; an existing glossary turns the new prompt off."""
    service = _Service({"glossary": [{"name": "a"}]})
    use = True and asyncio.run(handler._is_first_conversion(service, "p1"))
    assert use is False
    assert handler._glossary_template(use) is ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT

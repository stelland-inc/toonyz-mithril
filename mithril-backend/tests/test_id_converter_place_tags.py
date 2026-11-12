"""#970 child 5: place-tag siblings of the IdConverter prompts, template selection, location-owner QA."""

import asyncio

from app.config import Settings
from app.core.id_converter_qa import build_id_converter_qa_report, evaluate_location_owner_qa
from app.prompts.id_converter import (
    ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT,
    ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT,
    GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT,
    GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,
)
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.workers.handlers import id_converter_generation as handler

_GLOSSARY = [{"name": "수완", "variants": [{"id": "C_SUWAN_PRESENT", "description": "d"}]}]
_LOCATION_HEAD = "CRITICAL INSTRUCTION - LOCATION IDs:"
_DIALOGUE_HEAD = "CRITICAL INSTRUCTION - DIALOGUE PROTECTION:"


def test_gate_defaults_off():
    assert Settings.model_fields["id_converter_place_tags_enabled"].default is False


# --- chunk tagger -------------------------------------------------------------


def test_chunk_places_prompt_adds_location_section_before_dialogue_protection():
    base = ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT.render(
        chunk_text="본문", glossary=_GLOSSARY, previous_context="앞"
    )
    places = ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT.render(
        chunk_text="본문", glossary=_GLOSSARY, previous_context="앞"
    )
    assert _LOCATION_HEAD in places
    assert "Never use a location that belongs to a different character or building." in places
    assert _LOCATION_HEAD not in base
    assert places.index(_LOCATION_HEAD) < places.index(_DIALOGUE_HEAD)
    # Only the section is added: removing it gives back the live prompt.
    section = places[places.index(_LOCATION_HEAD) : places.index(_DIALOGUE_HEAD)]
    assert places.replace(section, "") == base


def test_chunk_places_insert_ignores_anchor_text_in_the_chunk():
    chunk = _DIALOGUE_HEAD + " 본문"
    places = ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT.render(
        chunk_text=chunk, glossary=_GLOSSARY, previous_context=""
    )
    assert places.count(_LOCATION_HEAD) == 1
    assert places.endswith("TEXT TO TAG:\n" + chunk)


def test_chunk_template_selection(monkeypatch):
    monkeypatch.setattr(handler.settings, "id_converter_place_tags_enabled", False, raising=False)
    assert handler._chunk_tag_only_template() is ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT
    monkeypatch.setattr(handler.settings, "id_converter_place_tags_enabled", True, raising=False)
    assert handler._chunk_tag_only_template() is ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT


def test_live_chunk_template_untouched():
    assert ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT.id == "id_converter_chunk_tag_only"
    assert ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT.version == "v1"
    assert ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT.id == "id_converter_chunk_tag_only_places"
    assert ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT.version == "v1"


# --- glossary -----------------------------------------------------------------


def test_glossary_places_prompt_adds_only_the_location_section():
    p = GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT
    assert "## Location granularity (LOCATION entities)" in p
    assert "수완의 집 주방 and 태섭의 집 주방 are two entities" in p
    assert "## Location granularity" not in GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT
    start = p.index("## Location granularity")
    end = p.index("## Role Classification")
    assert p[:start] + p[end:] == GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT


def test_glossary_places_render_shapes():
    t = ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT
    assert t.render(text="x", file_uri="gs://f") == GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT
    assert t.render(text="x", file_uri=None) == GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT + "\nTEXT CONTENT:\nx"


def test_glossary_template_selection():
    places = ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT
    assert handler._glossary_template(True, True) is places
    assert handler._glossary_template(True, False) is ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT
    assert handler._glossary_template(True) is ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT
    # Not a first conversion (source facts off): the place gate alone changes nothing.
    assert handler._glossary_template(False, True) is ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT
    assert handler._glossary_template(False) is ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT
    assert ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT.version == "v3"
    assert places.id == "id_converter_glossary_source_facts_places" and places.version == "v2"


class _FakeProvider:
    def __init__(self):
        self.calls = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append({"prompt": prompt, "schema": schema, **kwargs})
        return {"entities": []}, {}


def test_analyze_uses_places_template(monkeypatch):
    provider = _FakeProvider()
    monkeypatch.setattr(handler, "get_llm_provider", lambda _name: provider)
    asyncio.run(handler._analyze_glossary_with_gemini("본문", None, "k", source_facts=True, place_tags=True))
    call = provider.calls[0]
    assert call["prompt"] == ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT.render(text="본문", file_uri=None)
    assert call["meta"]["prompt_version"] == "v2"
    # the schema is the source-facts schema, unchanged by the place rule
    assert call["schema"] == handler._glossary_response_schema(True)


def test_both_new_templates_registered():
    ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert {"id_converter_chunk_tag_only_places", "id_converter_glossary_source_facts_places"} <= ids


# --- QA -----------------------------------------------------------------------


def _loc(name):
    return {"name": name, "type": "LOCATION", "variants": [{"id": "L_X", "description": "d"}]}


def test_qa_warns_on_the_repro_glossary():
    """Suwan has a kitchen and a yard, Taeseob only a house: his kitchen gets tagged as Suwan's."""
    item = evaluate_location_owner_qa([_loc("수완의 집 주방"), _loc("수완의 집 마당"), _loc("태섭의 집")])
    assert item.status == "fail"
    assert item.metrics["violations"] == [{"kind": "owner_has_building_only", "owner": "태섭"}]


def test_qa_warns_on_an_unowned_location_when_two_owners_appear():
    item = evaluate_location_owner_qa([_loc("수완의 집 주방"), _loc("태섭의 집 주방"), _loc("주방")])
    assert item.status == "fail"
    assert item.metrics["violations"] == [{"kind": "unowned_location", "entity_name": "주방"}]


def test_qa_passes_owner_qualified_rooms_for_both_owners():
    item = evaluate_location_owner_qa([_loc("수완의 집 주방"), _loc("태섭의 집 주방"), _loc("태섭의 집")])
    assert item.status == "pass"


def test_qa_passes_when_both_owners_are_building_level():
    assert evaluate_location_owner_qa([_loc("수완의 집"), _loc("태섭의 집")]).status == "pass"


def test_qa_not_applicable_with_one_owner_and_ignores_other_types():
    glossary = [_loc("수완의 집 주방"), _loc("공원"), {"name": "태섭의 집", "type": "ITEM", "variants": []}]
    assert evaluate_location_owner_qa(glossary).status == "not_applicable"
    assert evaluate_location_owner_qa([]).status == "not_applicable"


def test_report_item_only_with_the_gate():
    glossary = [{"name": "수완", "type": "CHARACTER", "isProtagonist": True,
                 "variants": [{"id": "C_SUWAN_PRESENT", "description": "d"}]}]
    off = build_id_converter_qa_report("j", glossary)
    on = build_id_converter_qa_report("j", glossary, location_owner_qa=True)
    assert len(off["items"]) == 3
    assert [i["item"] for i in on["items"][:3]] == [i["item"] for i in off["items"]]
    assert on["items"][3]["item"] == "location_owner"
    assert on["overall_pass"] == off["overall_pass"]  # not_applicable does not change the verdict

"""#1122 D7, R8: an English project's glossary is written in English, and its gender cues are read."""

import asyncio

import pytest

from app.core.character_facts_lint import has_gender_cue
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.workers.handlers import id_converter_generation as handler
from tests.test_id_converter_glossary_source_facts import _FakeProvider

GATES = [(False, False), (True, False), (True, True)]


@pytest.mark.parametrize("source_facts,place_tags", GATES)
def test_each_gate_has_an_english_sibling(source_facts, place_tags):
    korean = handler._glossary_template(source_facts, place_tags)
    english = handler._glossary_template(source_facts, place_tags, english=True)
    assert (english.id, english.version) == (f"{korean.id}_en", f"{korean.version}-en")
    assert english in ALL_PROMPT_TEMPLATES

    text = english.render(text="story", file_uri=None)
    assert "MUST be written in ENGLISH" in text and "English description concise" in text
    assert "KOREAN" not in text and "Korean description" not in text
    assert 'description: "demon sword, base form"' in text and "처형 직전" not in text
    assert ("she / her" in text) is source_facts
    assert text.endswith("TEXT CONTENT:\nstory")
    assert english.render(text="story", file_uri="u") == text.removesuffix("\nTEXT CONTENT:\nstory")


@pytest.mark.parametrize("english", [False, True])
@pytest.mark.parametrize("source_facts,place_tags", GATES)
def test_the_job_sends_the_project_language(monkeypatch, source_facts, place_tags, english):
    provider = _FakeProvider([])
    monkeypatch.setattr(handler, "get_llm_provider", lambda _name: provider)
    asyncio.run(handler._analyze_glossary_with_gemini(
        "story", None, "key", source_facts=source_facts, place_tags=place_tags, english=english))
    template = handler._glossary_template(source_facts, place_tags, english)
    call = provider.calls[0]
    assert call["prompt"] == template.render(text="story", file_uri=None)
    assert call["meta"]["prompt_version"] == template.version


@pytest.mark.parametrize("quote,gender,ok", [
    ("she smiled", "female", True),
    ("Lady Ashford", "female", True),
    ("Mr. Kim", "male", True),
    ("his sword", "male", True),
    ("the Prince", "male", True),
    ("she took his hand", "female", True),   # she outranks he
    ("she took his hand", "male", False),
    ("I miss you", "female", False),          # "miss" the verb is no title
    ("the guard", "male", False),
    ("I said", "female", False),
    ("그는", "male", True),                    # the Korean cues still count
])
def test_english_gender_cues(quote, gender, ok):
    assert has_gender_cue(quote, gender, english=True) is ok


@pytest.mark.parametrize("quote,gender", [("she smiled", "female"), ("Mr. Kim", "male")])
def test_english_cues_do_not_count_for_a_korean_project(quote, gender):
    assert has_gender_cue(quote, gender) is False


@pytest.mark.parametrize("english,expected", [(True, "female"), (False, "unknown")])
def test_the_gender_survives_post_processing_on_an_english_project(english, expected):
    entities = [{"name": "Ana", "type": "CHARACTER", "role": "main", "variants": [
        {"id": "C_ANA_PRESENT", "description": "d", "gender": "female", "genderEvidence": "she"}]}]
    handler._postprocess_glossary_entities(entities, True, english)
    assert entities[0]["variants"][0]["gender"] == expected
